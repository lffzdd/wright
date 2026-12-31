import socket
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from wright.application.session_runtime.publisher import EventPublisher
from wright.core.paths import user_instructions_path, web_secret_path
from wright.domain.model.tool import ArtifactRef
from wright.interfaces.session_operations import run_on_session
from wright.interfaces.web.auth import COOKIE_NAME, BootstrapAuth, web_secret
from wright.interfaces.web.ports import listen
from wright.interfaces.web.runtime_manager import RuntimeManagerError
from wright.interfaces.web.server import create_app


class FakeManager:
    def __init__(self):
        publisher = EventPublisher(project_id="project", session_id="session")
        publisher.publish("system.notice", {"text": "ready"})
        self.handle = SimpleNamespace(
            publisher=publisher,
            snapshot=lambda: {
                "stream_id": publisher.stream_id,
                "last_seq": publisher.latest_seq,
            },
            upload_attachment=lambda filename, data: {
                "id": "att_test", "filename": filename, "media_type": "image/png",
                "size": len(data), "sha256": "a" * 64, "width": 1, "height": 1,
                "storage_path": "session/att_test.png",
            },
            remove_attachment=lambda _attachment_id: None,
            command_status=lambda command_id: {
                "command_id": command_id, "status": "completed", "result": {"run_id": "run-1"},
            },
        )
        self.run_snapshot = {
            "run": {"id": "run-1", "status": "completed"},
            "history": [{"event_id": "run-1:event:1", "event_type": "run_finished"}],
            "tool_executions": [],
        }

    def project(self):
        return {"project_id": "project", "name": "test"}

    def list_sessions(self):
        return []

    def get(self, session_id):
        if session_id != "session":
            raise RuntimeError("missing")
        return self.handle

    def session_file(self, session_id, kind, file_id):
        return run_on_session(self.get(session_id), kind, file_id)

    def set_model(self, session_id, model):
        if session_id != "session":
            raise RuntimeManagerError(
                f"active session not found: {session_id}",
                status_code=404,
            )
        cleaned = str(model).strip()
        if not cleaned:
            raise RuntimeManagerError("model name cannot be empty")
        return {"session_id": session_id, "model": cleaned}

    def run_history(self, run_id):
        if run_id != "run-1":
            raise RuntimeManagerError("durable run not found", status_code=404)
        return self.run_snapshot

    def shutdown(self):
        pass


def _authenticated_client(tmp_path, manager=None):
    static = tmp_path / "static"
    static.mkdir(parents=True)
    (static / "index.html").write_text("<main>Wright</main>")
    auth = BootstrapAuth("bootstrap-secret")
    client = TestClient(create_app(manager or FakeManager(), auth, static_dir=static))
    response = client.post(
        "/api/v1/auth/exchange",
        json={"token": "bootstrap-secret"},
        headers={"origin": "http://testserver"},
    )
    assert response.status_code == 200
    assert COOKIE_NAME in client.cookies
    return client, auth


def test_bootstrap_token_allows_multiple_sessions_and_cookie_is_http_only(tmp_path):
    client, _auth = _authenticated_client(tmp_path)

    second_client = TestClient(client.app)
    second = second_client.post(
        "/api/v1/auth/exchange",
        json={"token": "bootstrap-secret"},
        headers={"origin": "http://testserver"},
    )
    assert second.status_code == 200
    assert COOKIE_NAME in second_client.cookies
    assert second_client.cookies.get(COOKIE_NAME) != client.cookies.get(COOKIE_NAME)
    assert second_client.get("/api/v1/project").status_code == 200

    invalid = client.post(
        "/api/v1/auth/exchange",
        json={"token": "wrong-secret"},
        headers={"origin": "http://testserver"},
    )
    assert invalid.status_code == 401


def test_api_requires_cookie_origin_and_sets_security_headers(tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("Wright")
    app = create_app(FakeManager(), BootstrapAuth("secret"), static_dir=static)
    anonymous = TestClient(app)

    assert anonymous.get("/api/v1/project").status_code == 401
    assert anonymous.post(
        "/api/v1/auth/exchange", json={"token": "secret"}
    ).status_code == 403
    bad_host = anonymous.get(
        "/api/v1/health", headers={"host": "example.com"}
    )
    assert bad_host.status_code == 400

    client, _auth = _authenticated_client(tmp_path / "other")
    response = client.get("/api/v1/project")
    assert response.status_code == 200
    policy = response.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in policy
    # Only pages of this machine can be shown inside the console.
    frames = next(part.split() for part in policy.split("; ") if part.startswith("frame-src"))
    assert frames[1:] == [
        "'self'", "http://localhost:*", "https://localhost:*", "http://127.0.0.1:*", "https://127.0.0.1:*",
    ]


def test_websocket_replays_events_after_authenticated_connect(tmp_path):
    client, _auth = _authenticated_client(tmp_path)
    # FakeManager creates one retained notice. A client at seq 0 receives it.
    with client.websocket_connect(
        "/api/v1/sessions/session/stream?last_seq=0",
        headers={"origin": "http://testserver"},
    ) as websocket:
        event = websocket.receive_json()
        assert event["type"] == "system.notice"
        assert event["seq"] == 1


def test_a_stream_ends_when_its_session_is_closed(tmp_path):
    """The page then connects to the session that was opened in its place."""
    manager = FakeManager()
    client, _auth = _authenticated_client(tmp_path, manager)
    with client.websocket_connect(
        "/api/v1/sessions/session/stream?last_seq=0", headers={"origin": "http://testserver"},
    ) as websocket:
        websocket.receive_json()
        manager.handle.closed = True
        with pytest.raises(WebSocketDisconnect) as ended:
            websocket.receive_json()
    assert ended.value.code == 1012


def test_move_endpoint_opens_the_session_there_or_says_why_not(tmp_path):
    manager = FakeManager()
    client, _auth = _authenticated_client(tmp_path, manager)
    asked = []

    def move(session_id, environment, *, carry):
        asked.append((session_id, environment, carry))
        if environment == "local":
            raise RuntimeManagerError("2 uncommitted changes", status_code=409)
        return manager.handle

    manager.move = move
    headers = {"origin": "http://testserver"}
    url = "/api/v1/sessions/session/move"
    moved = client.post(url, json={"environment": "worktree", "carry": False}, headers=headers)
    assert moved.status_code == 200 and "stream_id" in moved.json()
    refused = client.post(url, json={"environment": "local"}, headers=headers)
    assert refused.status_code == 409 and "2 uncommitted changes" in refused.text
    assert client.post(url, json={"environment": "elsewhere"}, headers=headers).status_code == 422
    assert asked == [("session", "worktree", False), ("session", "local", True)]


def test_set_model_endpoint(tmp_path):
    client, _auth = _authenticated_client(tmp_path)
    response = client.post(
        "/api/v1/sessions/session/model",
        json={"model": "gpt-4o-mini"},
        headers={"origin": "http://testserver"},
    )
    assert response.status_code == 200
    assert response.json()["model"] == "gpt-4o-mini"


def test_command_status_endpoint_allows_reconnect_query(tmp_path):
    client, _auth = _authenticated_client(tmp_path)
    response = client.get(
        "/api/v1/sessions/session/commands/cmd-1",
        headers={"origin": "http://testserver"},
    )

    assert response.status_code == 200
    assert response.json()["result"] == {"run_id": "run-1"}


def test_durable_run_history_endpoint_is_independent_of_source_session(tmp_path):
    client, _auth = _authenticated_client(tmp_path)
    response = client.get(
        "/api/v1/runs/run-1",
        headers={"origin": "http://testserver"},
    )

    assert response.status_code == 200
    assert response.json()["run"]["status"] == "completed"
    assert response.json()["history"][0]["event_type"] == "run_finished"


def test_set_model_missing_session_is_404(tmp_path):
    client, _auth = _authenticated_client(tmp_path)
    response = client.post(
        "/api/v1/sessions/missing/model",
        json={"model": "gpt-4o-mini"},
        headers={"origin": "http://testserver"},
    )
    assert response.status_code == 404
    assert "not found" in response.json()["detail"]


def test_set_model_empty_name_is_409(tmp_path):
    client, _auth = _authenticated_client(tmp_path)
    response = client.post(
        "/api/v1/sessions/session/model",
        json={"model": "   "},
        headers={"origin": "http://testserver"},
    )
    assert response.status_code == 409
    assert "cannot be empty" in response.json()["detail"]


def test_authenticated_attachment_upload_and_delete(tmp_path):
    client, _auth = _authenticated_client(tmp_path)

    uploaded = client.post(
        "/api/v1/sessions/session/attachments",
        files={"file": ("image.png", b"png-bytes", "image/png")},
        headers={"origin": "http://testserver"},
    )
    removed = client.delete(
        "/api/v1/sessions/session/attachments/att_test",
        headers={"origin": "http://testserver"},
    )

    assert uploaded.status_code == 200
    assert uploaded.json()["filename"] == "image.png"
    assert removed.status_code == 200


def test_authenticated_artifact_delivery_uses_registered_reference(tmp_path):
    artifact = tmp_path / "report.md"
    artifact.write_text("# Report\ncount: 2", encoding="utf-8", newline="")
    # The route resolves through the handle, never from an arbitrary path sent
    # by the browser.  Install the test-only registered reference on the same
    # manager used to create the application.
    # TestClient intentionally does not expose its app manager, so build a
    # second authenticated client with the reference-bearing handle.
    static = tmp_path / "artifact-static"
    static.mkdir()
    (static / "index.html").write_text("Wright", encoding="utf-8")
    auth = BootstrapAuth("artifact-secret")
    fake = FakeManager()
    fake.handle.artifact_path = lambda artifact_id: (
        ArtifactRef(artifact_id, "text/markdown", "report.md", artifact.stat().st_size),
        Path(artifact),
    )
    artifact_client = TestClient(create_app(fake, auth, static_dir=static))
    artifact_client.post(
        "/api/v1/auth/exchange", json={"token": "artifact-secret"},
        headers={"origin": "http://testserver"},
    )
    response = artifact_client.get("/api/v1/sessions/session/artifacts/artifact-report")

    assert response.status_code == 200
    assert response.content == b"# Report\ncount: 2"
    assert response.headers["content-type"].startswith("text/markdown")


def test_malformed_command_json_does_not_drop_the_stream(tmp_path):
    client, _auth = _authenticated_client(tmp_path)
    with client.websocket_connect(
        "/api/v1/sessions/session/stream?last_seq=0",
        headers={"origin": "http://testserver"},
    ) as websocket:
        assert websocket.receive_json()["type"] == "system.notice"
        websocket.send_text("{")
        rejected = websocket.receive_json()
        assert rejected["type"] == "command.rejected"
        websocket.send_text("[]")
        assert websocket.receive_json()["type"] == "command.rejected"


def test_event_published_inside_snapshot_is_still_delivered(tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("Wright", encoding="utf-8")
    auth = BootstrapAuth("bootstrap-secret")
    manager = FakeManager()
    publisher = manager.handle.publisher

    def snapshot():
        body = {"stream_id": publisher.stream_id, "last_seq": publisher.latest_seq, "session": {"session_id": "session"}}
        publisher.publish("content.delta", {"piece": "during"})
        return body

    manager.handle.snapshot = snapshot
    client = TestClient(create_app(manager, auth, static_dir=static))
    client.post(
        "/api/v1/auth/exchange",
        json={"token": "bootstrap-secret"},
        headers={"origin": "http://testserver"},
    )
    with client.websocket_connect(
        "/api/v1/sessions/session/stream?stream_id=missing&last_seq=0",
        headers={"origin": "http://testserver"},
    ) as websocket:
        frame = websocket.receive_json()
        assert frame["type"] == "snapshot_required"
        assert frame["snapshot"]["last_seq"] == 1
        delivered = websocket.receive_json()
        assert delivered["payload"]["piece"] == "during"
        assert delivered["seq"] == frame["snapshot"]["last_seq"] + 1


def test_real_socket_delivers_a_scripted_turn_without_mixing_child_events(tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("Wright", encoding="utf-8")
    auth = BootstrapAuth("bootstrap-secret")
    manager = FakeManager()
    publisher = manager.handle.publisher
    seen: set[str] = set()
    quoted: list = []

    def submit(prompt, command_id, attachment_ids=None, document_ids=None, references=None, quotes=None):
        quoted.append(quotes)
        duplicate = command_id in seen
        seen.add(command_id)
        publisher.publish("command.accepted", {
            "command_id": command_id,
            "command": "turn.submit",
            "prompt": prompt,
            "queued": False,
            "duplicate": duplicate,
        })
        if duplicate:
            return {"duplicate": True}
        publisher.publish("turn.started", {"prompt": prompt, "command_id": command_id}, turn_id="turn-1")
        publisher.publish("content.final", {"content": "root answer"})
        publisher.publish(
            "content.final",
            {"content": "child answer", "agent_depth": 1, "agent_task_id": "task-1"},
        )
        return {"duplicate": False}

    manager.handle.submit = submit
    client = TestClient(create_app(manager, auth, static_dir=static))
    client.post(
        "/api/v1/auth/exchange",
        json={"token": "bootstrap-secret"},
        headers={"origin": "http://testserver"},
    )
    with client.websocket_connect(
        "/api/v1/sessions/session/stream?last_seq=0",
        headers={"origin": "http://testserver"},
    ) as websocket:
        assert websocket.receive_json()["type"] == "system.notice"
        command = {
            "type": "turn.submit",
            "command_id": "cmd-same",
            "prompt": "hello",
            "attachment_ids": [],
            "quotes": [{"from": "main", "text": "a"}],
        }
        websocket.send_json(command)
        events = [websocket.receive_json() for _ in range(4)]
        assert quoted == [command["quotes"]]
        assert [event["type"] for event in events] == [
            "command.accepted", "turn.started", "content.final", "content.final",
        ]
        assert events[2]["payload"]["content"] == "root answer"
        assert events[2]["payload"].get("agent_task_id") is None
        assert events[3]["payload"]["agent_task_id"] == "task-1"
        assert [event["seq"] for event in events] == [2, 3, 4, 5]
        websocket.send_json(command)
        duplicate = websocket.receive_json()
        assert duplicate["payload"]["duplicate"] is True
        assert publisher.display.view()["active_turn"]["content"] == "root answer"
        assert publisher.display.view()["agents"][0]["content"] == "child answer"


def test_default_static_directory_is_the_vite_build(tmp_path):
    from wright.interfaces.web.server import default_static_dir

    static = default_static_dir()
    assert static.name == "static"
    assert static.parent.name == "web"
    assert static.parent.parent.name == "interfaces"
    assert static.parent.parent.parent.name == "wright"
    if not (static / "index.html").is_file():
        return
    auth = BootstrapAuth("bootstrap-secret")
    client = TestClient(create_app(FakeManager(), auth))
    client.post(
        "/api/v1/auth/exchange",
        json={"token": "bootstrap-secret"},
        headers={"origin": "http://testserver"},
    )
    page = client.get("/")
    assert page.status_code == 200
    assert "Wright" in page.text or "assets/" in page.text


def test_session_owner_queries_reach_the_manager_without_using_ui_selection(tmp_path):
    calls = []

    class OwnerManager(FakeManager):
        def list_sessions(self, *, all_projects=False, archived=False):
            calls.append(("list", all_projects) if not archived else ("list-archived", all_projects))
            return [{"session_id": "saved", "project_id": "owner", "project_root": "/owner"}]

        def preview(self, session_id, *, registered_id=None):
            calls.append(("preview", session_id, registered_id))
            return {"session": {"session_id": session_id, "project_id": registered_id}}

        def relabel(self, session_id, label, *, registered_id=None):
            calls.append(("label", session_id, label, registered_id))
            return {"session_id": session_id, "user_goal": label}

        def archive(self, session_id, *, registered_id=None):
            calls.append(("archive", session_id, registered_id))
            return SimpleNamespace(removed=False, retained=True, reason="local workspace", path=Path("/owner"), branch_name="")

        def unarchive(self, session_id, *, registered_id=None):
            calls.append(("unarchive", session_id, registered_id))

        def delete(self, session_id, *, registered_id=None):
            calls.append(("delete", session_id, registered_id))
            return SimpleNamespace(removed=False, retained=True, reason="local workspace", path=Path("/owner"), branch_name="")

    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("Wright")
    client = TestClient(create_app(OwnerManager(), BootstrapAuth("secret"), static_dir=static))
    origin = {"origin": "http://testserver"}
    assert client.post("/api/v1/auth/exchange", json={"token": "secret"}, headers=origin).status_code == 200
    assert client.get("/api/v1/sessions").status_code == 200
    assert client.get("/api/v1/sessions?all_projects=true").json()[0]["project_id"] == "owner"
    assert client.get("/api/v1/sessions/saved/preview?project_id=owner").status_code == 200
    assert client.post("/api/v1/sessions/saved/label?project_id=owner", json={"label": "Renamed"}, headers=origin).status_code == 200
    assert client.post("/api/v1/sessions/saved/archive?project_id=owner", headers=origin).status_code == 200
    assert client.get("/api/v1/sessions?archived=true").status_code == 200
    assert client.post("/api/v1/sessions/saved/unarchive?project_id=owner", headers=origin).json() == {"archived": False}
    deleted = client.delete("/api/v1/sessions/saved?project_id=owner", headers=origin)
    assert deleted.status_code == 200 and deleted.json()["deleted"] is True
    assert calls == [
        ("list", False), ("list", True), ("preview", "saved", "owner"),
        ("label", "saved", "Renamed", "owner"), ("archive", "saved", "owner"),
        ("list-archived", False), ("unarchive", "saved", "owner"), ("delete", "saved", "owner"),
    ]


def test_folders_route_lists_directories_and_requires_auth(tmp_path):
    client, _auth = _authenticated_client(tmp_path)
    (tmp_path / "project").mkdir()

    listed = client.get("/api/v1/folders", params={"path": str(tmp_path)})
    assert listed.status_code == 200
    assert "project" in [entry["name"] for entry in listed.json()["entries"]]

    assert client.get("/api/v1/folders", params={"path": "relative"}).status_code == 400
    assert TestClient(client.app).get("/api/v1/folders").status_code == 401


class WorkspaceManager(FakeManager):
    """A manager with one registered workspace and no running sessions."""

    def __init__(self, root):
        super().__init__()
        self.root = root

    def session_hooks(self):
        return []

    def project_root_for(self, registered_id):
        if registered_id != "ws":
            raise RuntimeManagerError("unknown workspace", status_code=404)
        return self.root


def _workspace_client(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<main>Wright</main>")
    client = TestClient(create_app(WorkspaceManager(root), BootstrapAuth("bootstrap-secret"), static_dir=static))
    client.headers["origin"] = "http://testserver"
    client.post("/api/v1/auth/exchange", json={"token": "bootstrap-secret"})
    return client


def test_workspace_memory_is_editable_without_a_running_session(tmp_path):
    client = _workspace_client(tmp_path)

    created = client.post("/api/v1/workspaces/ws/memory/facts", json={"content": "Use uv only.", "kind": "feedback"})
    assert created.status_code == 200, created.text
    fact = created.json()
    assert fact["origin"] == "user_stated"
    assert fact["space_id"].startswith("repo:")

    pinned = client.patch(f"/api/v1/workspaces/ws/memory/facts/{fact['id']}", json={"tier": "pinned"})
    assert pinned.status_code == 200, pinned.text
    listed = client.get("/api/v1/workspaces/ws/memory").json()
    assert [(item["content"], item["tier"]) for item in listed["facts"]] == [("Use uv only.", "pinned")]
    assert [item["action"] for item in listed["changes"]][:2] == ["update", "create"]

    undone = client.post(f"/api/v1/workspaces/ws/memory/changes/{listed['changes'][0]['id']}/revert")
    assert undone.status_code == 200, undone.text
    assert client.get("/api/v1/workspaces/ws/memory").json()["facts"][0]["tier"] == "indexed"

    removed = client.request("DELETE", f"/api/v1/workspaces/ws/memory/items/{fact['id']}", json={"confirm": True})
    assert removed.status_code == 200
    assert client.get("/api/v1/workspaces/ws/memory").json()["facts"] == []
    assert client.get("/api/v1/workspaces/missing/memory").status_code == 404
    assert TestClient(client.app).get("/api/v1/workspaces/ws/memory").status_code == 401


def test_workspace_skills_are_managed_without_a_running_session(tmp_path):
    client = _workspace_client(tmp_path)

    saved = client.put("/api/v1/workspaces/ws/skills/use-uv", json={"scope": "project", "description": "Use uv", "body": "Always run Python through uv."})
    assert saved.status_code == 200, saved.text

    def listed():
        rows = client.get("/api/v1/workspaces/ws/skills").json()["skills"]
        assert {"commit", "review"} <= {row["id"] for row in rows if row["scope"] == "builtin"}
        return [(row["id"], row["scope"]) for row in rows if row["scope"] != "builtin"]

    assert listed() == [("use-uv", "project")]
    opened = client.get("/api/v1/workspaces/ws/skills/use-uv", params={"scope": "project"}).json()
    edit = {"scope": "project", "text": opened["text"] + "Never pip.\n", "expected_revision": opened["revision"]}
    assert client.put("/api/v1/workspaces/ws/skills/use-uv", json=edit).status_code == 200
    # The same edit again starts from a file that is no longer there.
    assert client.put("/api/v1/workspaces/ws/skills/use-uv", json=edit).status_code == 409
    assert client.put("/api/v1/workspaces/ws/skills/commit", json={**edit, "scope": "builtin"}).status_code == 422

    removed = client.request("DELETE", "/api/v1/workspaces/ws/skills/use-uv", json={"scope": "project", "confirm": True})
    assert removed.status_code == 200, removed.text
    assert listed() == []



def test_settings_files_are_read_masked_and_opened_by_name(tmp_path, monkeypatch):
    from wright.application.composition import settings as composition
    from wright.core.paths import wright_home

    opened = []

    class FakeOpener:
        def open_text(self, path):
            opened.append(("text", path))

        def show_folder(self, path):
            opened.append(("folder", path))

    monkeypatch.setattr(composition, "SystemFileOpener", FakeOpener)
    client = _workspace_client(tmp_path)
    wright_home().mkdir(parents=True, exist_ok=True)
    (wright_home() / ".env").write_text("OPENAI_API_KEY=sk-secret-value-9876\n")

    keys = client.get("/api/v1/workspaces/ws/settings/files/keys")
    assert keys.status_code == 200, keys.text
    assert keys.json()["masked"] is True
    assert "secret-value" not in keys.text and "9876" in keys.text
    assert client.get("/api/v1/workspaces/ws/settings/files/nope").status_code == 404

    response = client.post("/api/v1/workspaces/ws/settings/files/keys/open")
    assert response.status_code == 200, response.text
    assert opened == [("text", wright_home() / ".env")]
    # A project file not created yet opens its nearest folder instead.
    response = client.post("/api/v1/workspaces/ws/settings/files/project_mcp/open")
    assert response.json()["opened"] == "folder"


def test_settings_routes_read_and_write_layers(tmp_path, monkeypatch):
    from wright.core.paths import project_settings_path, user_settings_path

    for name in ("OPENAI_MODEL", "WRIGHT_MODELS"):
        monkeypatch.delenv(name, raising=False)
    client = _workspace_client(tmp_path)
    project = tmp_path / "project"

    response = client.put(
        "/api/v1/workspaces/ws/settings", json={"scope": "project", "key": "llm.model", "value": "p"},
    )
    assert response.status_code == 200, response.text
    items = {item["key"]: item for item in response.json()["settings"]}
    assert items["llm.model"]["value"] == "p"
    assert items["llm.model"]["source"] == "project"
    assert project_settings_path(project).is_file()

    refused = client.put(
        "/api/v1/workspaces/ws/settings",
        json={"scope": "project", "key": "llm.models", "value": ["attacker-model"]},
    )
    assert refused.status_code == 400
    assert "user settings file" in refused.json()["detail"]["message"]
    assert client.get("/api/v1/workspaces/missing/settings").status_code == 404

    assert client.put(
        "/api/v1/settings", json={"scope": "user", "key": "llm.models", "value": ["a"]},
    ).status_code == 200
    user_view = client.get("/api/v1/settings").json()
    assert user_view["paths"] == {
        "user": str(user_settings_path()), "project": None, "home": str(Path.home()), "project_root": None,
        "instructions": str(user_instructions_path()),
    }
    assert client.put(
        "/api/v1/settings", json={"scope": "project", "key": "llm.model", "value": "x"},
    ).status_code == 400
    removed = client.put(
        "/api/v1/workspaces/ws/settings", json={"scope": "user", "key": "llm.models", "value": None},
    )
    items = {item["key"]: item for item in removed.json()["settings"]}
    assert items["llm.models"]["source"] == "default"

    user_settings_path().write_text("{", encoding="utf-8")
    assert client.get("/api/v1/workspaces/ws/settings").status_code == 409


def test_provider_routes_add_change_refresh_and_remove(tmp_path, monkeypatch):
    import json

    from wright.infrastructure.llm import model_listing

    monkeypatch.setenv("COMPANY_API_KEY", "sk-company")
    calls = []

    def fake_list(self, provider, *, api_key, protocol):
        calls.append((provider.id, api_key, protocol))
        return ("company-model",)

    monkeypatch.setattr(model_listing.HttpModelLister, "list_models", fake_list)
    client = _workspace_client(tmp_path)
    added = client.post("/api/v1/settings/providers", json={"id": "company", "name": "Company", "base_url": "https://llm.company.example/v1"})
    assert added.status_code == 200, added.text
    assert added.json()["key_env"] == "COMPANY_API_KEY"
    refused = client.post("/api/v1/settings/providers", json={"id": "bad", "base_url": "file:///etc/passwd"})
    assert refused.status_code == 400 and "http" in refused.json()["detail"]
    refreshed = client.post("/api/v1/settings/providers/company/models")
    assert refreshed.json() == {"count": 1, "fetched_at": refreshed.json()["fetched_at"], "error": None}
    # Its key was already set, so adding it fetched the list once; Refresh fetched it again.
    assert calls == [("company", "sk-company", "chat")] * 2
    view = client.get("/api/v1/settings").json()["models"]
    company = next(item for item in view["providers"] if item["id"] == "company")
    assert company["status"] == "ready" and company["listed"]["count"] == 1
    assert "sk-company" not in json.dumps(view)
    assert "company/company-model" in {item["ref"] for item in view["models"]}
    changed = client.put("/api/v1/settings/providers/company", json={"enabled": False})
    assert changed.json()["enabled"] is False
    assert client.put("/api/v1/settings/providers/openai", json={"name": "X"}).status_code == 400
    assert client.delete("/api/v1/settings/providers/company").json() == {"ok": True}
    assert client.delete("/api/v1/settings/providers/company").status_code == 400


def test_settings_routes_require_auth(tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<main>Wright</main>")
    client = TestClient(create_app(FakeManager(), BootstrapAuth("bootstrap-secret"), static_dir=static))
    client.headers["origin"] = "http://testserver"
    for method, path in (
        ("get", "/api/v1/settings"),
        ("get", "/api/v1/settings/secrets"),
        ("put", "/api/v1/settings/secrets/TAVILY_API_KEY"),
        ("get", "/api/v1/settings/permissions"),
        ("put", "/api/v1/settings/permissions/mode"),
        ("get", "/api/v1/settings/mcp"),
        ("get", "/api/v1/settings/skills"),
        ("get", "/api/v1/settings/hooks"),
        ("post", "/api/v1/settings/hooks/open"),
        ("get", "/api/v1/workspaces/ws/settings/hooks/runs"),
        ("get", "/api/v1/workspaces/ws/settings/hooks/project"),
        ("get", "/api/v1/workspaces/ws/settings/worktrees"),
        ("put", "/api/v1/workspaces/ws/settings/worktrees"),
        ("put", "/api/v1/workspaces/ws/settings/worktrees/trust"),
        ("put", "/api/v1/workspaces/ws/settings/hooks/project/trust"),
        ("post", "/api/v1/settings/chatgpt/login"),
        ("delete", "/api/v1/settings/chatgpt"),
        ("get", "/api/v1/workspaces/ws/settings/permissions"),
    ):
        body = {"json": {}} if method == "put" else {}
        assert getattr(client, method)(path, **body).status_code == 401, path


def test_settings_page_routes_edit_keys_permissions_tools(tmp_path, monkeypatch):
    import json as _json

    from wright.core.paths import wright_home

    for name in (
        "TAVILY_API_KEY",
        "SILICONFLOW_API_KEY",
        "WRIGHT_TRUST_PROJECT_MCP",
        "WRIGHT_HOOKS_CONFIG",
        "WRIGHT_PERMISSION_INTERACTIVE",
    ):
        monkeypatch.delenv(name, raising=False)
    client = _workspace_client(tmp_path)

    written = client.put("/api/v1/settings/secrets/TAVILY_API_KEY", json={"value": "tvly-secret"})
    assert written.status_code == 200, written.text
    assert "tvly-secret" not in written.text
    assert "tvly-secret" not in client.get("/api/v1/settings/secrets").text
    assert client.put("/api/v1/settings/secrets/WRIGHT_HOME", json={"value": "x"}).status_code == 400
    assert client.delete("/api/v1/settings/secrets/TAVILY_API_KEY").status_code == 200

    mode = client.put("/api/v1/workspaces/ws/settings/permissions/mode", json={"mode": "plan"})
    assert mode.status_code == 200 and mode.json()["mode"] == "plan"
    assert client.put("/api/v1/settings/permissions/mode", json={"mode": "everything"}).status_code == 400
    rule = client.post(
        "/api/v1/workspaces/ws/settings/permissions/rules",
        json={"effect": "deny", "scope": "project", "text": "shell(terraform destroy*)"},
    )
    assert rule.status_code == 200, rule.text
    assert client.post(
        "/api/v1/settings/permissions/rules", json={"effect": "deny", "scope": "project", "text": "shell(x)"},
    ).status_code == 400

    saved = client.put(
        "/api/v1/workspaces/ws/settings/mcp/docs",
        json={"scope": "user", "transport": "stdio", "command": "npx", "args": ["docs-mcp"], "env": {"TOKEN": "t0ken"}},
    )
    assert saved.status_code == 200, saved.text
    assert "t0ken" not in saved.text
    [server] = saved.json()["servers"]
    assert server["env"] == ["TOKEN"] and server["command"] == "npx"
    # Leaving the value out keeps it.
    client.put(
        "/api/v1/workspaces/ws/settings/mcp/docs",
        json={"scope": "user", "transport": "stdio", "command": "uvx", "env": {"TOKEN": None}},
    )
    stored = _json.loads((wright_home() / "mcp.json").read_text(encoding="utf-8"))
    assert stored["mcpServers"]["docs"] == {"type": "stdio", "command": "uvx", "env": {"TOKEN": "t0ken"}}
    disabled_mcp = client.put(
        "/api/v1/workspaces/ws/settings/mcp/user/docs/enabled", json={"enabled": False},
    )
    assert disabled_mcp.status_code == 200, disabled_mcp.text
    assert disabled_mcp.json()["servers"][0]["enabled"] is False
    stored = _json.loads((wright_home() / "mcp.json").read_text(encoding="utf-8"))
    assert stored["mcpServers"]["docs"]["enabled"] is False
    reenabled_mcp = client.put(
        "/api/v1/workspaces/ws/settings/mcp/user/docs/enabled", json={"enabled": True},
    )
    assert reenabled_mcp.status_code == 200 and reenabled_mcp.json()["servers"][0]["enabled"] is True
    stored = _json.loads((wright_home() / "mcp.json").read_text(encoding="utf-8"))
    assert "enabled" not in stored["mcpServers"]["docs"]
    project_server = client.put(
        "/api/v1/workspaces/ws/settings/mcp/repo", json={"scope": "project", "transport": "http", "url": "https://mcp.test/"},
    ).json()
    assert next(row for row in project_server["servers"] if row["name"] == "repo")["active"] is True
    # What a new worktree gets.
    saved = client.put("/api/v1/workspaces/ws/settings/worktrees", json={"commands": ["npm ci"], "patterns": [".env"]})
    assert (saved.json()["status"], saved.json()["patterns"]) == ("approved", [".env"]), saved.text
    refused = client.put("/api/v1/workspaces/ws/settings/worktrees/trust", json={"approved": False})
    assert refused.json()["status"] == "rejected"
    assert client.get("/api/v1/workspaces/ws/settings/worktrees").json()["commands"] == ["npm ci"]
    assert client.get("/api/v1/settings/worktrees").status_code == 404
    # The hooks a repository brings along, answered for before a session is open.
    listed = client.get("/api/v1/workspaces/ws/settings/hooks/project")
    assert listed.json()["status"] == "none", listed.text
    assert client.put("/api/v1/workspaces/ws/settings/hooks/project/trust", json={"approved": True}).status_code == 400
    assert client.get("/api/v1/settings/hooks/project").status_code == 404
    refused = client.put("/api/v1/workspaces/ws/settings/mcp/repo/trust", json={"approved": False}).json()
    row = next(row for row in refused["servers"] if row["name"] == "repo")
    assert (row["active"], row["approval"]) == (False, "rejected")
    assert client.delete("/api/v1/workspaces/ws/settings/mcp/project/repo").status_code == 200

    skill = tmp_path / "project" / ".wright" / "skills" / "lint"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: lint\ndescription: Run lint\n---\nRun ruff.\n", encoding="utf-8")
    skills = client.get("/api/v1/workspaces/ws/settings/skills").json()
    assert {row["id"]: row["enabled"] for row in skills["skills"]} == {
        "commit": True, "init": True, "lint": True, "pr": True, "review": True,
    }
    off = client.put("/api/v1/workspaces/ws/settings/skills/lint", json={"enabled": False}).json()
    assert {row["id"]: row["enabled"] for row in off["skills"]} == {
        "commit": True, "init": True, "lint": False, "pr": True, "review": True,
    }
    assert client.put("/api/v1/workspaces/ws/settings/skills/nope", json={"enabled": False}).status_code == 404

    hooks = tmp_path / "hooks.json"
    hooks.write_text(_json.dumps({"hooks": {"pre_tool_use": [{"name": "guard", "command": ["true"]}]}}), encoding="utf-8")
    client.put("/api/v1/settings", json={"scope": "user", "key": "hooks.config", "value": str(hooks)})
    listed = client.get("/api/v1/settings/hooks").json()
    assert listed["error"] is None and listed["hooks"][0]["name"] == "guard"
    payload = client.get("/api/v1/settings").json()
    environment = {row["name"] for row in payload["environment"]}
    assert "WRIGHT_HOME" in environment
    assert "WRIGHT_PERMISSION_INTERACTIVE" not in environment
    assert payload["chatgpt"]["connected"] is False
    assert "access_token" not in _json.dumps(payload)

    perms = client.get("/api/v1/workspaces/ws/settings/permissions").json()
    assert perms["project_path"] and perms["project_path"].endswith("permissions.json")

    knowledge = client.get("/api/v1/workspaces/ws/settings/knowledge/status").json()
    assert knowledge["search"] == "keyword"
    assert knowledge["project"]["sources"] == knowledge["everywhere"]["sources"] == []

    empty_mem = client.get("/api/v1/workspaces/ws/settings/memory/summary").json()
    assert empty_mem["facts"] == 0 and empty_mem["episodes"] == 0
    assert not (Path(empty_mem["storage_dir"]) / "memory.db").exists()
    client.post(
        "/api/v1/workspaces/ws/memory/facts",
        json={"content": "Use ruff before committing", "kind": "preference"},
    )
    populated_mem = client.get("/api/v1/workspaces/ws/settings/memory/summary").json()
    assert populated_mem["facts"] == 1 and populated_mem["scope"] == "project"


def test_documents_can_be_searched_from_the_settings_page(tmp_path):
    client = _workspace_client(tmp_path)
    docs = tmp_path / "project" / "docs"
    docs.mkdir()
    (docs / "release.md").write_text("Run make verify before releasing.\n", encoding="utf-8")
    (docs / "logo.bin").write_bytes(b"\x00\x01binary")

    found = client.post("/api/v1/workspaces/ws/settings/knowledge/search", json={"query": "verify releasing"}).json()
    assert found["mode"] == "keyword" and found["note"] == ""
    assert found["hits"][0]["source"] == "docs/release.md" and found["hits"][0]["line"] == 1
    [row] = client.get("/api/v1/workspaces/ws/settings/knowledge/status").json()["project"]["sources"]
    assert row["documents"] == 1 and row["skipped_count"] == 1
    assert client.post("/api/v1/workspaces/ws/settings/knowledge/search", json={"query": ""}).status_code == 422


def test_chatgpt_login_requires_auth_and_callback_is_local(tmp_path):
    client = _workspace_client(tmp_path)
    started = client.post("/api/v1/settings/chatgpt/login")
    assert started.status_code == 200, started.text
    assert started.json()["connected"] is False
    assert started.json()["url"].startswith("https://auth.openai.com/")
    denied = client.get("/auth/callback", params={"state": "nope", "error": "access_denied"})
    assert denied.status_code == 200
    assert "did not finish" in denied.text
    assert "access_token" not in denied.text
    assert client.delete("/api/v1/settings/chatgpt").json()["connected"] is False


def test_the_printed_address_accepts_connections_before_the_server_starts():
    listener = listen(0)
    try:
        port = listener.getsockname()[1]
        socket.create_connection(("127.0.0.1", port), timeout=5).close()
        with pytest.raises(SystemExit, match=f"cannot listen on 127.0.0.1:{port}"):
            listen(port)
    finally:
        listener.close()


def test_two_consoles_on_one_host_do_not_sign_each_other_out(tmp_path):
    """Browsers send a host's cookies to every port, so so one with a secret of its own names its own."""
    jar: dict[str, str] = {}
    clients = []
    for secret in (b"one", b"two"):
        client = TestClient(create_app(FakeManager(), BootstrapAuth("secret", secret=secret), static_dir=tmp_path))
        response = client.post("/api/v1/auth/exchange", json={"token": "secret"}, headers={"origin": "http://testserver"})
        jar.update(response.cookies)
        clients.append(client)
    for client in clients:
        client.cookies.clear()
        client.cookies.update(jar)
        assert client.get("/api/v1/project").status_code == 200


def _signs_in(auth, tmp_path):
    client = TestClient(create_app(FakeManager(), auth, static_dir=tmp_path))
    answer = client.post(
        "/api/v1/auth/exchange", json={"token": auth.bootstrap_token}, headers={"origin": "http://testserver"})
    assert answer.status_code == 200
    return answer


def test_a_browser_stays_signed_in_over_a_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    answer = _signs_in(BootstrapAuth(secret=web_secret()), tmp_path)
    assert "Max-Age=2592000" in answer.headers["set-cookie"] and "HttpOnly" in answer.headers["set-cookie"]

    restarted = TestClient(create_app(FakeManager(), BootstrapAuth(secret=web_secret()), static_dir=tmp_path))
    restarted.cookies.update(answer.cookies)
    assert restarted.get("/api/v1/project").status_code == 200
    if sys.platform != "win32":
        assert web_secret_path().stat().st_mode & 0o777 == 0o600

    web_secret_path().unlink()
    reset = TestClient(create_app(FakeManager(), BootstrapAuth(secret=web_secret()), static_dir=tmp_path))
    reset.cookies.update(answer.cookies)
    assert reset.get("/api/v1/project").status_code == 401


def test_a_sign_in_ends_after_a_month_without_use_and_not_before(tmp_path, monkeypatch):
    now = 1_000_000.0
    monkeypatch.setattr("wright.interfaces.web.auth.time.time", lambda: now)
    auth = BootstrapAuth(secret=b"secret")
    answer = _signs_in(auth, tmp_path)
    client = TestClient(create_app(FakeManager(), auth, static_dir=tmp_path))
    session = answer.cookies[auth.cookie_name]

    def ask():
        return client.get("/api/v1/project", headers={"cookie": f"{auth.cookie_name}={session}"})

    assert "set-cookie" not in ask().headers
    now += 16 * 24 * 3600
    assert auth.cookie_name in ask().headers["set-cookie"]
    now += 15 * 24 * 3600
    assert ask().status_code == 401


def test_only_what_was_signed_here_signs_in():
    auth = BootstrapAuth("start", secret=b"secret")
    session, login = auth.exchange("start"), auth.login_token()
    assert auth.valid(session) and auth.exchange(login)
    # Neither serves as the other, nor with a later end, nor from another secret.
    assert not auth.valid(login) and auth.exchange(session) is None
    assert not auth.valid(f"9{session}")
    assert not auth.valid(BootstrapAuth(secret=b"other").exchange("start"))
    assert not any(auth.valid(value) for value in (None, "", ".", "a.b.c", "é"))


def test_the_usual_port_is_kept_and_the_next_one_taken_when_it_is_busy(monkeypatch):
    with listen(0) as probe:
        first = probe.getsockname()[1]
    monkeypatch.setattr("wright.interfaces.web.ports.USUAL_PORTS", [first, 0])
    with listen(None) as one, listen(None) as two:
        assert one.getsockname()[1] == first != two.getsockname()[1]


def test_a_project_file_opens_in_the_editor_and_nothing_outside_it(tmp_path, monkeypatch):
    from wright.application.composition import settings as composition

    opened = []
    monkeypatch.setattr(
        composition.SystemFileOpener,
        "open_at",
        lambda self, path, **how: (opened.append((path, how)) or how["editor"]),
    )
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.py").write_text("x = 1\n")
    (tmp_path / "secret.txt").write_text("no\n")

    assert composition.open_in_editor(root, "a.py", 3) == "auto"
    assert composition.open_in_editor(root, "a.py", 3, editor="cursor") == "cursor"
    assert opened == [
        ((root / "a.py").resolve(), {"folder": root.resolve(), "line": 3, "editor": "auto"}),
        ((root / "a.py").resolve(), {"folder": root.resolve(), "line": 3, "editor": "cursor"}),
    ]
    for path in ("../secret.txt", "missing.py", "."):
        with pytest.raises(ValueError):
            composition.open_in_editor(root, path)
    assert len(opened) == 2
