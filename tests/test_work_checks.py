"""Questions kept for a work, asked again after a change."""

from __future__ import annotations

import argparse
import json
import time

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from tests.model_helpers import use_local_provider
from tests.responses import response
from wright.application.composition import runtime as assembly
from wright.application.composition.work_checks import MAX_CHECKS, WorkChecks
from wright.application.composition.works import WorkSettings
from wright.application.lifecycle import LifecycleManager
from wright.core.paths import project_id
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

    WorkSettings("en").save(work, {"instructions": "Be brief.", "blocks": []})
    changed = _run(web, work)["checks"][0]
    assert changed["base"]["text"] == "answer 1" and changed["latest"]["text"] == "answer 2"
    assert changed["latest"]["made"]["instructions"] == "Be brief." and changed["base"]["made"]["blocks"] == ["read"]
    assert "Be brief." in json.dumps(web.model.requests[-1])

    taken = web.post(f"/works/{work}/checks/{check['id']}/accept").json()["checks"][0]
    assert taken["base"]["text"] == "answer 2" and not taken["latest"]
    # It leaves no conversation behind.
    checkpoints = web.manager.directory.checkpoints
    assert not checkpoints.trial_session_ids() and not web.manager.list_sessions()


@pytest.mark.parametrize("call", [
    {"name": "write", "arguments": {"file": "a.txt", "content": "x"}},
    {"name": "shell", "arguments": {"command": "touch a.txt"}},
])
def test_nothing_is_changed_and_what_the_work_wanted_is_told(web, call, monkeypatch):
    monkeypatch.setenv("WRIGHT_PERMISSION_MODE", "bypass")
    work = _work(blocks=["read", "edit", "shell"])
    web.model.calls = [{"id": "c1", **call}]
    web.post(f"/works/{work}/checks", json={"prompt": "Make a file"})
    check = _run(web, work)["checks"][0]
    assert not (web.root / "a.txt").exists()
    assert [item["tool"] for item in check["base"]["refused"]] == [call["name"]]
    # Told where it meets the limit, and not before: the answer is to be the one it gives in earnest.
    assert "test question" not in json.dumps(web.model.requests[0]) and "interaction-mode" not in json.dumps(web.model.requests[0])
    assert "test question" in json.dumps(web.model.requests[1])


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
