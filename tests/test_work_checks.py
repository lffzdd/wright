"""Questions kept for a work, asked again after a change."""

from __future__ import annotations

import argparse
import json
import socket
import sys
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from tests.model_helpers import use_local_provider
from tests.responses import response
from tests.runtime_helpers import posix_only
from wright.application.composition import runtime as assembly
from wright.application.composition.capabilities import local_permission_service
from wright.application.composition.work_checks import MAX_CHECKS, WorkChecks
from wright.application.composition.works import WorkSettings
from wright.application.lifecycle import LifecycleManager
from wright.application.permission.start import StartPermissions
from wright.core.paths import project_copies_dir, project_id
from wright.domain.model.lifecycle import HookRegistration
from wright.domain.model.session.authorization import SessionAuthorization
from wright.domain.policy.permission.rule_names import rule_for_run
from wright.domain.policy.permission.settings import PermissionRule
from wright.domain.policy.permission.types import AuthorizationChange
from wright.infrastructure.workspace import project_copies
from wright.interfaces.web.check_routes import add_check_routes
from wright.interfaces.web.runtime_manager import RuntimeManager


class Model:
    model = "offline"
    transport_name = "chat"
    context_limit = 128_000

    def __init__(self):
        self.requests, self.calls, self.fails = [], [], False

    def __call__(self, request, *_args, **_kwargs):
        self.requests.append([dict(message) for message in request])
        if self.fails:
            raise RuntimeError("out of order")
        if self.calls and request[-1]["role"] != "tool":
            yield response(calls=self.calls)
            return
        yield response(content=f"answer {len(self.requests)}")


@pytest.fixture
def web(monkeypatch, tmp_path):
    model = Model()
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("OPENAI_MODEL", "offline")
    use_local_provider(monkeypatch, models=("offline",))
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(assembly, "load_env", lambda: None)
    monkeypatch.setattr(assembly, "LLMClient", lambda **_: model)
    monkeypatch.setattr("wright.application.composition.project_mcp.load_mcp_configs", lambda *_args, **_options: [])
    monkeypatch.setattr(assembly, "load_lifecycle_manager", lambda *a, **k: LifecycleManager("test"))
    root = tmp_path / "project"
    root.mkdir()
    manager = RuntimeManager(root, capacity=1, base_args=argparse.Namespace())
    router, app = APIRouter(), FastAPI()
    add_check_routes(router, Depends(lambda: None), manager)
    app.include_router(router)
    client = TestClient(app)
    client.model, client.manager, client.root = model, manager, root
    yield client
    manager.shutdown()


def _work(**values):
    return WorkSettings("en").save(None, {"name": "Letters", "instructions": "Be kind.", "blocks": ["read"], **values})["id"]


def _run(web, work, **body):
    where = {"project_id": project_id(web.root)}
    assert web.post(f"/works/{work}/checks/run", json={**where, **body}).status_code == 200
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        view = web.get(f"/works/{work}/checks", params=where).json()
        if not any(item["state"] for item in view["checks"]):
            return view
        time.sleep(0.02)
    pytest.fail("the questions were not answered")


def test_the_first_answer_counts_until_the_user_takes_a_newer_one(web):
    work = _work()
    web.post(f"/works/{work}/checks", json={"prompt": " Broken pot? "})
    first = _run(web, work)
    check = first["checks"][0]
    assert check["prompt"] == "Broken pot?" and check["base"]["text"] == "answer 1" and not check["latest"]
    assert check["base"]["made"] == first["made"] and check["base"]["model"] == "offline"

    WorkSettings("en").save(work, {"instructions": "Be brief.", "blocks": ["instructions"]})
    changed = _run(web, work)["checks"][0]
    assert changed["base"]["text"] == "answer 1" and changed["latest"]["text"] == "answer 2"
    assert changed["latest"]["made"]["instructions"] == "Be brief." and changed["base"]["made"]["blocks"] == ["instructions", "read"]
    assert "Be brief." in json.dumps(web.model.requests[-1])

    taken = web.post(f"/works/{work}/checks/{check['id']}/accept").json()["checks"][0]
    assert taken["base"]["text"] == "answer 2" and not taken["latest"]
    # It leaves no conversation behind.
    checkpoints = web.manager.directory.checkpoints
    assert not checkpoints.trial_session_ids() and not web.manager.list_sessions()


WRITE = {"name": "write", "arguments": {"file": "a.txt", "content": "x\n"}}
sandboxed = pytest.mark.skipif(sys.platform != "darwin", reason="runs commands in the macOS sandbox")


def _shell(command, **more):
    return {"name": "shell", "arguments": {"command": command, **more}}


def _ask(web, call, **values):
    work = _work(**{"blocks": ["read", "edit", "shell"], **values})
    web.model.calls = [{"id": "c1", **call}]
    web.post(f"/works/{work}/checks", json={"prompt": "Do it"})
    check = _run(web, work)["checks"][0]
    assert not check["error"]
    return check["base"]


@posix_only  # No copies are made on Windows.
@pytest.mark.parametrize("call", [WRITE, pytest.param(_shell("echo x > a.txt"), marks=sandboxed)], ids=["write", "shell"])
def test_a_work_that_changes_files_does_so_in_a_copy_that_is_thrown_away(web, call):
    answer = _ask(web, call)
    assert [(item["path"], item["additions"]) for item in answer["changes"]] == [("a.txt", 1)]
    assert "+x" in answer["changes"][0]["patch"] and not answer["refused"] and not answer["read_only"]
    assert not list(web.root.iterdir()) and not list(project_copies_dir(web.root).iterdir())
    # It is not told, so that it answers as it does in earnest.
    assert "test question" not in json.dumps(web.model.requests)


def _allow_everything(web):
    """What a user may have allowed for their own conversations."""
    allowed = resource_rules(web.root)
    web.manager.directory.base_args.start_permissions = StartPermissions(
        mode="bypass", allow=(rule_for_run("outside_sandbox(echo *)", "allow"),), for_run_only=True)
    service = local_permission_service(web.root)
    service.commit(AuthorizationChange(persistent_rules=allowed), SimpleNamespace(
        authorization=SessionAuthorization("grants"), session_id="grants", workspace_dir=web.root, project_root=web.root,
        execution_mode="sandbox", environment="local"))


def resource_rules(root):
    return tuple(replace(rule, id=f"r{number}", lifetime="user") for number, rule in enumerate((
        PermissionRule("*", kind="directory", root=str(root.resolve()), operations=("file_read", "file_write"), recursive=True),
        PermissionRule.sandbox_network_grant(), PermissionRule.host_grant("127.0.0.1", 0, allow_private=True),
    )))


@pytest.mark.parametrize("call", [
    lambda root: {"name": "write", "arguments": {"file": f"{root}/a.txt", "content": "x"}},
    pytest.param(lambda root: _shell(f"echo x > {root}/a.txt"), marks=sandboxed),
    pytest.param(lambda root: _shell(f"echo x > {root}/a.txt", outside_sandbox=True, description="d"), marks=sandboxed),
    pytest.param(lambda root: _shell(f"echo x > {root}/a.txt", network=True), marks=sandboxed),
], ids=["write", "shell", "outside", "network"])
def test_the_project_itself_stays_as_it_is_whatever_the_user_allowed(web, call, monkeypatch):
    monkeypatch.setenv("WRIGHT_PERMISSION_MODE", "bypass")
    _allow_everything(web)
    answer = _ask(web, call(web.root.resolve()))
    assert not list(web.root.iterdir()) and not answer["changes"]


@sandboxed
def test_commands_in_a_copy_reach_no_server(web):
    _allow_everything(web)
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(0.2)
        port = server.getsockname()[1]
        answer = _ask(web, _shell(f"curl -s -m 3 http://127.0.0.1:{port}/ ; echo done > a.txt"))
        with pytest.raises(TimeoutError):
            server.accept()
    assert [item["path"] for item in answer["changes"]] == ["a.txt"]


@posix_only  # No copies are made on Windows.
def test_what_leaves_the_computer_or_outlives_the_copy_is_not_done(web):
    answer = _ask(web, {"name": "git_push", "arguments": {}}, blocks=["read", "edit", "shell", "git"])
    assert [item["tool"] for item in answer["refused"]] == ["git_push"]
    assert "copy of the project" in json.dumps(web.model.requests[1])


@posix_only  # No copies are made on Windows.
@pytest.mark.parametrize("why", ["hooks", "large"])
def test_without_a_copy_nothing_is_changed_and_what_the_work_wanted_is_told(web, why, monkeypatch):
    monkeypatch.setenv("WRIGHT_PERMISSION_MODE", "bypass")
    if why == "large":
        (web.root / "b.txt").write_text("b")
        monkeypatch.setattr(project_copies, "MAX_FILES", 0)
    else:
        def with_hook(*_args, **_options):
            manager = LifecycleManager("test")
            manager.register(HookRegistration(event="post_tool_use", callback=lambda _: None, name="mine"))
            return manager
        monkeypatch.setattr(assembly, "load_lifecycle_manager", with_hook)
    answer = _ask(web, WRITE)
    assert answer["read_only"] == why and [item["tool"] for item in answer["refused"]] == ["write"] and not answer["changes"]
    assert not (web.root / "a.txt").exists() and not list(project_copies_dir(web.root).iterdir())
    # Told where it meets the limit, and not before.
    first, second = map(json.dumps, web.model.requests[:2])
    assert "test question" not in first and "interaction-mode" not in first and "test question" in second


@posix_only  # No copies are made on Windows.
def test_a_question_that_changed_the_project_starts_again_from_before(web):
    (web.root / "a.txt").write_text("old\n")
    work = _work(blocks=["read", "edit", "shell"])
    talk = web.manager.create(environment="local", work=work, trial=True)
    talk.service.set_execution_policy(permission_mode="acceptEdits")
    web.model.calls = [{"id": "r", "name": "read", "arguments": {"file": "a.txt"}}]
    talk.submit("Read it", "c0")
    _until(lambda: talk.command_status("c0")["status"] == "completed")
    web.model.calls = [{"id": "e", "name": "edit", "arguments": {"file": "a.txt", "old_text": "old", "new_text": "new"}}]
    talk.submit("Fix it", "c1")
    _until(lambda: talk.command_status("c1")["status"] == "completed")
    assert (web.root / "a.txt").read_text() == "new\n"
    call = list(talk.runtime.session_state.tool_executions)[-1]
    where = {"project_id": project_id(web.root)}
    kept = {"prompt": "Fix it", "session_id": talk.session_id, "answer": "Done.", "call_id": call}
    check = web.post(f"/works/{work}/checks", json=kept, params=where).json()["checks"][0]
    assert [item["path"] for item in check["base"]["changes"]] == ["a.txt"] and "start" not in check
    web.model.calls = [{"id": "s", "name": "write", "arguments": {"file": "seen.txt", "content": "x"}},
                       {"id": "g", "name": "read", "arguments": {"file": "a.txt"}}]
    web.model.requests.clear()
    latest = _run(web, work)["checks"][0]["latest"]
    assert "old" in json.dumps([item for item in web.model.requests[-1] if item["role"] == "tool"])
    # Where the question starts from is no change of the answer.
    assert [item["path"] for item in latest["changes"]] == ["seen.txt"]
    assert (web.root / "a.txt").read_text() == "new\n"


def _until(done):
    deadline = time.monotonic() + 10
    while not done():
        assert time.monotonic() < deadline
        time.sleep(0.02)


def test_a_work_that_only_reads_needs_no_copy(web, monkeypatch):
    monkeypatch.setattr(project_copies.ProjectCopies, "create", lambda *_: pytest.fail("made a copy"))
    answer = _ask(web, WRITE, blocks=["read"])
    assert not answer["read_only"] and not (web.root / "a.txt").exists()


def test_questions_run_beside_the_open_session_and_take_no_place(web):
    work = _work(blocks=["read", "edit", "shell"])
    talk = web.manager.create(environment="local")
    for number in range(4):
        web.post(f"/works/{work}/checks", json={"prompt": f"question {number}"})
    root = web.root.resolve()
    held = talk.runtime.directory_coordinator.acquire(
        root, kind="turn", holder_id="other", session_id="other", label="session other",
    )
    try:
        assert all(item["base"] for item in _run(web, work)["checks"])
    finally:
        held.release()
    assert web.manager.get(talk.session_id).session_id == talk.session_id and not talk.closed


def test_a_question_that_fails_keeps_the_answers_it_has(web):
    work = _work()
    web.post(f"/works/{work}/checks", json={"prompt": "one"})
    _run(web, work)
    web.model.fails = True
    check = _run(web, work)["checks"][0]
    assert check["error"] and check["base"]["text"] == "answer 1"


def test_an_answer_from_the_workbench_is_kept_with_what_the_work_was_then(web):
    work = _work()
    talk = web.manager.create(environment="local", work=work, trial=True)
    WorkSettings("en").save(work, {"instructions": "Be brief."})
    kept = {"prompt": "Broken pot?", "session_id": talk.session_id, "answer": "We send a new one.", "tokens": 900}
    view = web.post(f"/works/{work}/checks", json=kept).json()
    base = view["checks"][0]["base"]
    assert base["text"] == "We send a new one." and base["tokens"] == 900
    assert base["made"]["instructions"] == "Be kind." and view["made"]["instructions"] == "Be brief."
    # The same question again is not a second one.
    assert len(web.post(f"/works/{work}/checks", json=kept).json()["checks"]) == 1


def test_wright_itself_has_questions_too_and_there_is_an_end_to_them(web):
    web.post("/works/wright/checks", json={"prompt": "hello"})
    assert _run(web, "wright")["checks"][0]["base"]["text"] == "answer 1"
    for number in range(MAX_CHECKS - 1):
        assert web.post("/works/wright/checks", json={"prompt": str(number)}).status_code == 200
    full = web.post("/works/wright/checks", json={"prompt": "one more"})
    assert full.status_code == 400 and full.json()["detail"]["code"] == "error.work_checks_full"


def test_questions_stay_out_of_the_file_that_is_given_away_and_go_with_the_work(web):
    work = _work()
    WorkChecks().keep(work, "a private question", None)
    WorkChecks().keep("ask", "another one", None)
    settings = WorkSettings("en")
    assert "private" not in settings.share(work)["text"]
    settings.delete(work)
    settings.delete("ask")
    assert not WorkChecks().list(work)
    # That one came with Wright and is as it came again, so its questions still have something to ask.
    assert WorkChecks().list("ask")
