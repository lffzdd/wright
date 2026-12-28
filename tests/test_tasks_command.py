"""/tasks: the person sees and stops what runs in the background."""

from __future__ import annotations

import time

import pytest

from tests import test_session_switching
from tests.responses import response
from tests.test_session_switching import directory as directory_fixture
from tests.test_session_switching import model as model_fixture
from wright.application.session.controls import apply_control, interpret_control
from wright.interfaces.commands import control_text
from wright.interfaces.i18n import set_locale
from wright.interfaces.interaction import InteractionHub
from wright.interfaces.rendering.tool import outcome
from wright.interfaces.session_handle import session_handle
from wright.interfaces.session_operations import run_on_session

model, directory = model_fixture, directory_fixture


class Starter(test_session_switching.Model):
    """Starts ``sleep`` in the background when asked to, and counts its requests."""

    requests = 0

    def __call__(self, messages, **kwargs):
        if kwargs.get("response_format"):
            yield from super().__call__(messages, **kwargs)
            return
        self.requests += 1
        last = messages[-1]
        if last["role"] == "user" and "start it" in str(last.get("content")):
            yield response(calls=[{"id": "call_1", "name": "shell", "arguments": {
                "command": "sleep 60", "run_in_background": True}}])
        else:
            yield response(content="done")


def _run(service, line):
    action = interpret_control(line)
    result = apply_control(service, action)
    return result, control_text(action, result, {})


@pytest.fixture
def opened(monkeypatch, directory, model):
    monkeypatch.setattr(test_session_switching.Model, "__call__", Starter.__call__)
    model.requests = 0
    found = directory.open(environment="local", interaction_broker=InteractionHub())
    found.service.set_execution_policy(permission_mode="bypass")
    yield found


def _until(check, what):
    deadline = time.monotonic() + 10
    while not check():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.02)


def test_a_background_command_is_listed_and_stopped_without_waking_the_agent(opened, model):
    service = opened.service
    command = service.submit("start it")["payload"]["command_id"]
    _until(lambda: service.command_status(command)["status"] == "completed", "the turn")
    assert service.view()["background_commands"] == 1 and not service.is_evictable()
    _, text = _run(service, "/tasks")
    assert "  1  sleep 60  (command · " in text and "/tasks stop NUMBER" in text

    handle = session_handle(opened)
    [listed] = run_on_session(handle, "snapshot", transcript=False)["background_tasks"]
    assert (listed["kind"], listed["name"], listed["ports"]) == ("command", "sleep 60", [])
    assert run_on_session(handle, "stop_background", "gone") == {"stopped": False}

    requests, seen = model.requests, handle.snapshot()["last_seq"]
    result, text = _run(service, "/tasks stop 1")
    assert result["tasks"] == [] and text == "Stopped: sleep 60"
    _until(service.is_evictable, "the end of the command")
    time.sleep(0.3)
    assert model.requests == requests
    assert handle.snapshot()["last_seq"] > seen  # a page that follows the session reads the list again
    assert _run(service, "/tasks")[1] == "Nothing is running in the background."


def test_a_number_that_is_not_there_stops_nothing():
    class Service:
        stopped = ()

        def background_tasks(self):
            return [{"number": 1, "kind": "agent", "id": "a1", "name": "Map the routes", "started_at": None, "ports": []}]

        def stop_background(self, task_id):
            self.stopped = (*self.stopped, task_id)
            return {"stopped": True}

    service = Service()
    text = _run(service, "/tasks stop 4")[1]
    assert "number 4" in text and "1  Map the routes  (agent)" in text and service.stopped == ()
    with pytest.raises(ValueError, match="/tasks stop NUMBER"):
        _run(service, "/tasks 1")
    _run(service, "/tasks stop all")
    assert service.stopped == ("a1",)


def test_a_running_subagent_is_told_more():
    class Service:
        told = ()

        def background_tasks(self):
            row = {"started_at": None, "ports": []}
            return [{"number": 1, "kind": "command", "id": "c1", "name": "sleep 60", **row},
                    {"number": 2, "kind": "agent", "id": "a1", "name": "Map the routes", **row}]

        def message_subagent(self, task_id, text):
            self.told = (*self.told, (task_id, text))

    service = Service()
    assert "/tasks tell NUMBER" in _run(service, "/tasks")[1]
    assert "Map the routes" in _run(service, "/tasks tell 2 look at  the tests")[1]
    assert service.told == (("a1", "look at  the tests"),)
    for line in ("/tasks tell 1 hi", "/tasks tell 2", "/tasks tell 9 hi"):
        with pytest.raises(ValueError, match="/tasks tell NUMBER"):
            _run(service, line)


def test_ports_are_shown_as_addresses():
    set_locale("en")
    task = {"number": 1, "kind": "command", "id": "c", "name": "npm run dev", "started_at": time.time() - 65, "ports": [5173]}
    text = control_text(interpret_control("/tasks"), {"tasks": [task]}, {})
    assert "1  npm run dev  (command · 1m 05s · http://localhost:5173)" in text


def test_a_command_left_running_is_told_to_the_person_and_not_to_the_agent():
    message = "Command is running in the background as command_id cmd_1. Use shell_output to look at it."
    for output in ("output", "output_so_far"):  # started there, or moved there after a while
        data = {"command_id": "cmd_1", "timed_out": False, "message": message, output: "ready\n"}
        assert outcome("shell", data).detail.plain == "ready\nRuns in the background. See or stop it with /tasks."
    ended = {"command_id": "cmd_1", "message": "The command has already ended", "output": "ready\n", "returncode": 0, "terminal": True}
    assert "already ended" in outcome("shell", ended).detail.plain
