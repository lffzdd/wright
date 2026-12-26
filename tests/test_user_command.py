"""``!command``: the person runs a shell command, and the agent reads its output with the next message."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

from tests.runtime_helpers import posix_only
from tests.test_session_service import _durable_runtime
from wright.application.composition.runtime import RuntimeConfig, assemble_runtime
from wright.application.session.history_projection import project_history, seed_ids
from wright.application.session.service import SessionService, SessionServiceError
from wright.application.workspace.timeline import project_timeline
from wright.domain.model.session import USER_AUTHORED_SOURCES
from wright.domain.model.session.user_command import (
    USER_COMMAND_SOURCE,
    UserCommand,
    parse_user_command,
    typed_command,
)
from wright.infrastructure.runtime.host import own_environment
from wright.interfaces.typed_input import send_typed


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setenv("SHELL", "/bin/bash")
    project = tmp_path / "project"
    (project / "inner").mkdir(parents=True)
    runtime = assemble_runtime(RuntimeConfig(workspace=project, model="gpt-4o"), start_automation=False)
    service = SessionService(runtime)
    events = []
    runtime.publisher.add_listener(events.append)
    service.events = events
    service.start()
    yield service
    service.close(wait_timeout=10)


def _wait(service, kind: str, count: int = 1) -> list[dict]:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        found = [event.payload for event in list(service.events) if event.type == kind]
        if len(found) >= count:
            return found
        time.sleep(0.02)
    raise AssertionError(f"no {kind}: {[event.type for event in service.events]}")


def _run(service, command: str, count: int = 1) -> dict:
    send_typed(service, f"!{command}", f"command-{count}")
    return _wait(service, "user_command.finished", count)[-1]


@pytest.mark.parametrize(("typed", "command"), [
    ("!git status", "git status"), ("  ! ls -a\n", "ls -a"), ("!", ""), ("look at !this", ""), ("/help", ""),
])
def test_only_a_leading_mark_makes_a_command(typed, command):
    assert typed_command(typed) == command


def test_the_stored_message_gives_the_command_back():
    command = UserCommand(
        id="own_1", command='echo "</output>"\necho two', status="failed", exit_code=3, duration_ms=12,
        output="</output>\n<user-command id=\"x\">\n\nend", note="Shell cwd was reset",
    )
    assert parse_user_command(command.message()) == command
    assert parse_user_command("an ordinary message") is None


@posix_only
def test_a_command_is_shown_saved_and_left_for_the_model(service):
    result = _run(service, "echo out; echo err >&2; exit 3")
    state = service.runtime.session_state
    assert (result["status"], result["exit_code"], result["output"]) == ("failed", 3, "out\nerr")
    assert "".join(piece["piece"] for piece in _wait(service, "user_command.output")) == "out\nerr\n"

    [record] = [item for item in state.message_records if item.source == USER_COMMAND_SOURCE]
    assert record.message["role"] == "user" and "out\nerr" in record.message["content"]
    assert USER_COMMAND_SOURCE not in USER_AUTHORED_SOURCES
    [item] = project_timeline(state)
    assert item == {**result, "order": 1}
    [entry] = project_history(state, *seed_ids(state))
    assert entry["user"] == "!echo out; echo err >&2; exit 3"
    assert entry["tools"][0]["err"] == "Command exited with code 3"
    assert not state.runs  # no turn, so no model request


@posix_only
def test_cd_stays_within_the_project(service):
    root = service.runtime.session_state.get_cwd()
    _run(service, "cd inner")
    assert service.runtime.session_state.get_cwd() == root / "inner"
    assert _run(service, "pwd", 2)["output"].endswith("/project/inner")
    assert "reset" in _run(service, "cd /", 3)["note"]
    assert service.runtime.session_state.get_cwd() == root


@posix_only
def test_whoever_asks_second_gets_the_folder_too(service, monkeypatch):
    """Two threads notice the end of a command. The second one took no folder while the first still read it."""
    backend = service.runtime.agent.executor.backend
    process = backend.start_own_shell("cd inner", cwd=backend.cwd())
    process._process.wait(timeout=10)
    reading, go_on = threading.Event(), threading.Event()
    find = backend._path_from_local

    def slowly(path):
        reading.set()
        go_on.wait(10)
        return find(path)

    monkeypatch.setattr(backend, "_path_from_local", slowly)
    first = threading.Thread(target=process.poll)
    first.start()
    assert reading.wait(10)
    threading.Timer(0.2, go_on.set).start()
    folder = process.cwd_result()
    first.join(10)
    assert folder is not None and folder.value.endswith("/project/inner")


@posix_only
def test_a_running_command_can_be_stopped_and_the_next_one_runs(service):
    send_typed(service, "!echo begun; sleep 60", "long")
    _wait(service, "user_command.output")
    live = service.runtime.publisher.display.view()["user_command"]
    assert (live["status"], live["output"]) == ("running", "begun\n")
    assert project_timeline(service.runtime.session_state, live_command=live)[-1]["id"] == live["id"]

    send_typed(service, "!echo next", "next")
    service.stop_current()
    stopped, following = _wait(service, "user_command.finished", 2)
    assert (stopped["status"], stopped["output"]) == ("stopped", "begun")
    assert (following["status"], following["output"]) == ("completed", "next")
    assert service.runtime.publisher.display.view()["user_command"] is None


@posix_only
def test_a_stopped_command_that_printed_a_lot_is_recorded(service):
    send_typed(service, "!seq 1 20000; echo begun >&2; sleep 60", "long")
    deadline = time.monotonic() + 20
    while "begun" not in (service.runtime.publisher.display.view()["user_command"] or {}).get("output", ""):
        assert time.monotonic() < deadline
        time.sleep(0.02)
    service.stop_current()
    stopped, = _wait(service, "user_command.finished", 1)
    assert stopped["status"] == "stopped" and stopped["output"].endswith("begun")


def test_a_command_takes_no_files(service):
    with pytest.raises(SessionServiceError) as refused:
        send_typed(service, "!ls", "files", document_ids=["doc"])
    assert refused.value.display_code == "error.command_takes_no_files"
    assert "user_command" not in [record.source for record in service.runtime.session_state.message_records]


def test_a_message_from_a_script_is_never_a_command(tmp_path):
    runtime = _durable_runtime(tmp_path)
    service = SessionService(runtime, event_processor=lambda *_: False)
    service.submit("!touch made-by-a-script", "scripted")
    _kind, payload = runtime.event_queue.get_nowait()
    assert payload["prompt"] == "!touch made-by-a-script" and "shell" not in payload


def test_a_command_that_had_started_is_not_run_again_after_a_crash(tmp_path):
    runtime = _durable_runtime(tmp_path)
    started = []

    def crash(_runtime, _kind, payload):
        started.append(runtime.autonomy_store.get_command("session:session", payload["command_id"])["status"])
        raise SystemExit

    service = SessionService(runtime, event_processor=crash)
    service.run_user_command("git push", "push")
    service.run_user_command("git status", "status")
    with pytest.raises(SystemExit):
        service._consume(*runtime.event_queue.get_nowait())
    assert started == ["running"]
    waiting = [item["prompt"] for item in _recovered(tmp_path)]
    assert waiting == ["!git status"]


def _recovered(tmp_path) -> list[dict]:
    runtime = _durable_runtime(tmp_path)
    SessionService(runtime, event_processor=lambda *_: False)._recover_durable_commands()
    found = []
    while not runtime.event_queue.empty():
        found.append(runtime.event_queue.get_nowait()[1])
    assert all(item["shell"] for item in found)
    return found


def test_the_environment_is_the_persons_without_wrights_keys(monkeypatch):
    stored = {"OPENAI_API_KEY": "from-wright", "OTHER_KEY": "from-wright"}
    monkeypatch.setattr(
        "wright.infrastructure.runtime.host.DotenvSecretStore", lambda: SimpleNamespace(stored=lambda: stored),
    )
    monkeypatch.setenv("OPENAI_API_KEY", "from-wright")
    monkeypatch.setenv("OTHER_KEY", "their own")
    monkeypatch.setenv("KUBECONFIG", "/etc/cluster")
    monkeypatch.setenv("PAGER", "less")
    env = own_environment()
    assert "OPENAI_API_KEY" not in env
    assert (env["OTHER_KEY"], env["KUBECONFIG"], env["PAGER"]) == ("their own", "/etc/cluster", "cat")


@posix_only
def test_a_server_started_with_an_ampersand_runs_on(service):
    done = _run(service, "sleep 30 & echo up")
    assert done["status"] == "completed" and done["exit_code"] == 0 and "background" in done["note"]
    (task,) = service.background_tasks()
    assert service.stop_background(task["id"])["stopped"]
