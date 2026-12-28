"""Looking at a session that does not run reads what is saved of it, and starts nothing."""

import argparse
import subprocess
import time

import pytest
from fastapi.testclient import TestClient

from tests.model_helpers import use_local_provider
from tests.responses import response
from wright.application.composition import runtime as assembly
from wright.application.lifecycle import LifecycleManager
from wright.interfaces.web.auth import BootstrapAuth
from wright.interfaces.web.runtime_manager import RuntimeManager
from wright.interfaces.web.server import create_app


class Model:
    model = "offline"
    transport_name = "chat"
    context_limit = 128_000

    def __call__(self, *_args, **_kwargs):
        yield response(content="The answer.")


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True)


@pytest.fixture
def manager(monkeypatch, tmp_path):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("OPENAI_MODEL", "offline")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    use_local_provider(monkeypatch, models=("offline",))
    monkeypatch.setattr(assembly, "load_env", lambda: None)
    monkeypatch.setattr(assembly, "LLMClient", lambda **_: Model())
    monkeypatch.setattr(assembly, "load_lifecycle_manager", lambda *a, **k: LifecycleManager("test"))
    root = tmp_path / "project"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    (root / "a.txt").write_text("one\n")
    _git(root, "add", "."), _git(root, "commit", "-qm", "first")
    made = RuntimeManager(root, capacity=2, base_args=argparse.Namespace())
    yield made
    made.shutdown()


@pytest.fixture
def client(manager, tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<title>Wright</title>")
    client = TestClient(create_app(manager, BootstrapAuth("secret"), static_dir=static))
    client.headers["origin"] = "http://testserver"
    assert client.post("/api/v1/auth/exchange", json={"token": "secret"}).status_code == 200
    return client


@pytest.fixture
def talk(manager):
    handle = manager.create(environment="local")
    handle.submit("What does it do?", "c1")
    deadline = time.monotonic() + 10
    while handle.command_status("c1").get("status") != "completed" and time.monotonic() < deadline:
        time.sleep(0.01)
    return handle.session_id


READS = (
    "context/request?raw=true", "context/detail?category=user", "context/detail?turn=0", "turns/0/requests", "skills",
    "changes?scope=unstaged&patches=true", "changes/a.txt?scope=unstaged", "review", "review?scope=turn", "grants", "branch",
)


def test_it_reads_the_same_as_while_it_ran(manager, client, talk):
    (manager.project_root / "a.txt").write_text("two\n")
    base = f"/api/v1/sessions/{talk}"
    running = {path: client.get(f"{base}/{path}").json() for path in READS}
    manager.close(talk)
    path = manager.directory.checkpoints.path_for(talk)
    before = path.stat().st_mtime_ns

    for name in READS:
        answer = client.get(f"{base}/{name}")
        assert answer.status_code == 200, (name, answer.text)
        shown = answer.json()
        assert name != "context/request?raw=true" or shown.pop("saved") == "request"
        assert shown == running[name], name

    [request_id] = client.get(f"{base}/turns/0/requests").json()["requests"]
    recorded = client.get(f"{base}/requests/{request_id}").json()
    assert recorded["response"]["content"] == "The answer."
    assert manager.directory.active(talk) is None
    assert path.stat().st_mtime_ns == before


def test_what_changes_it_is_refused_until_it_runs(manager, client, talk):
    manager.close(talk)
    base = f"/api/v1/sessions/{talk}"
    version = client.get(f"{base}/grants").json()["version"]
    body = {"resource": {"kind": "sandbox_network"}, "lifetime": "session", "expected_version": version}
    assert client.post(f"{base}/grants", json=body).status_code == 404
    assert client.post(f"{base}/policy", json={"permission_mode": "plan"}).status_code == 404

    manager.create(environment="local", resume=talk)
    # What was read before it ran still counts.
    assert client.post(f"{base}/grants", json=body).status_code == 200


def test_without_the_last_request_the_conversation_is_still_there(manager, client, talk):
    runtime = manager.get(talk).runtime
    log = runtime.agent.request_log.path
    manager.close(talk)
    log.unlink()

    shown = client.get(f"/api/v1/sessions/{talk}/context/request").json()
    assert shown["saved"] == "conversation"
    assert [item["category"] for item in shown["items"]].count("user") == 1
    assert shown["calibrated_used"] is None or shown["calibrated_used"] >= 0


def test_a_session_nobody_knows_is_still_missing(client):
    assert client.get("/api/v1/sessions/nothere/grants").status_code == 404


def test_a_side_conversation_is_shown_before_anything_was_asked_in_it(manager, client, talk):
    manager.close(talk)
    side = f"{talk}-side-0a1b2c3d"
    shown = client.get(f"/api/v1/sessions/{side}/preview")
    assert shown.status_code == 200, shown.text
    assert shown.json()["session"]["session_id"] == side
    assert not manager.directory.checkpoints.exists(side)
    assert manager.directory.active(side) is None and manager.directory.active(talk) is None
