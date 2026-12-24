"""Plan mode: the plan is written, the person looks at it, and one step starts the work."""

from __future__ import annotations

import pytest

from tests import test_session_switching
from tests.responses import response
from tests.test_session_switching import _count, _say, _until
from tests.test_session_switching import directory as directory_fixture
from tests.test_session_switching import model as model_fixture
from tests.test_session_switching import terminal as terminal_fixture
from tests.test_session_switching import tui as tui_fixture
from wright.application.session.controls import apply_control, interpret_control
from wright.application.session.directory import SessionDirectory
from wright.application.session_runtime.errors import SessionServiceError
from wright.application.workspace.modes import mode_notice, plan_ready
from wright.domain.model.session import Session
from wright.domain.policy.verifier import Verifier
from wright.interfaces.interaction import InteractionHub
from wright.interfaces.session_operations import session_operations

model, directory, terminal, tui = model_fixture, directory_fixture, terminal_fixture, tui_fixture

STEPS = [{"title": "read the parser", "status": "completed"}, {"title": "change it", "status": "pending"}]


def _planned(tmp_path, *, interaction="plan", permission="default"):
    session = Session.create("goal", tmp_path)
    session.authorization.set_modes(interaction_mode=interaction, permission_mode=permission)
    session.plan_manager.apply_steps(STEPS, objective="parse times")
    return session


@pytest.mark.parametrize("modes", [{"interaction": "plan"}, {"interaction": "agent", "permission": "plan"}])
def test_a_plan_with_open_steps_is_a_finished_answer_in_plan_mode(tmp_path, modes):
    session = _planned(tmp_path, **modes)
    assert Verifier().verify(session, "here is the plan").approved
    assert plan_ready(session)


def test_the_same_plan_is_unfinished_work_in_agent_mode(tmp_path):
    session = _planned(tmp_path, interaction="agent")
    assert not Verifier().verify(session, "done").approved
    assert not plan_ready(session)


def test_nothing_is_ready_without_open_steps(tmp_path):
    session = Session.create("goal", tmp_path)
    session.authorization.set_modes(interaction_mode="plan", permission_mode=None)
    assert not plan_ready(session)
    session.plan_manager.apply_steps([{"title": "look", "status": "completed"}], objective="look")
    assert not plan_ready(session)


def test_the_model_is_told_to_leave_the_steps_open(tmp_path):
    notice = mode_notice(_planned(tmp_path))
    assert "pending" in notice and "blocked" in notice
    assert "switch to agent mode" not in notice


class _Service:
    def __init__(self):
        self.calls = []

    def start_plan(self, prompt, *, permission_mode=None):
        self.calls.append((prompt, permission_mode))
        return {"payload": {}}


def test_start_takes_an_optional_permission_mode():
    service = _Service()
    apply_control(service, interpret_control("/start"))
    apply_control(service, interpret_control("/start acceptEdits"))
    assert [mode for _prompt, mode in service.calls] == [None, "acceptEdits"]
    assert all(prompt for prompt, _mode in service.calls)
    with pytest.raises(ValueError, match="permission mode"):
        apply_control(service, interpret_control("/start quickly"))


class Planner(test_session_switching.Model):
    """Writes a plan when asked for one, and answers with the last message otherwise."""

    def __call__(self, messages, **kwargs):
        # The mode and the plan are attached after what was typed.
        last = next((
            item for item in reversed(messages)
            if item["role"] == "tool" or str(item.get("content")).startswith(("plan it", "Carry out the plan"))
        ), messages[-1])
        text = str(last.get("content") or "")
        if kwargs.get("response_format"):
            yield from super().__call__(messages, **kwargs)
        elif last["role"] == "user" and "plan it" in text:
            yield response(calls=[{
                "id": "plan_1", "name": "update_plan", "arguments": {"objective": "parse times", "steps": STEPS},
            }])
        elif last["role"] == "user" and "Carry out" in text:
            yield response(calls=[{
                "id": "plan_2", "name": "update_plan", "arguments": {"steps": [{"id": "step_2", "status": "completed"}]},
            }])
        else:
            yield response(content="answered")


@pytest.fixture(autouse=True)
def plans(monkeypatch):
    monkeypatch.setattr(test_session_switching, "Model", Planner)


@pytest.fixture
def planned(directory):
    opened = directory.open(environment="local", interaction_broker=InteractionHub())
    opened.service.set_execution_policy(interaction_mode="plan")
    seen = []
    opened.publisher.add_listener(seen.append)
    _finish(opened.service, opened.service.submit("plan it"))
    return opened, seen


def _finish(service, accepted):
    command = accepted["payload"]["command_id"]
    test_session_switching.Terminal.wait(
        None, lambda: service.command_status(command)["status"] == "completed" and service.is_evictable(), command,
    )


def _ends(seen):
    return [event.payload.get("plan_ready") for event in seen if event.type == "turn.completed"]


def test_one_action_leaves_plan_mode_and_does_the_work(planned):
    opened, seen = planned
    assert _ends(seen) == [True]
    assert not [event for event in seen if event.payload.get("kind") == "completion_rejected"]

    _finish(opened.service, opened.service.start_plan("Carry out the plan.", permission_mode="acceptEdits"))

    authorization = opened.runtime.session_state.authorization
    assert (authorization.interaction_mode, authorization.permission_mode) == ("agent", "acceptEdits")
    assert opened.runtime.session_state.plan_manager.status == "completed"
    assert _ends(seen) == [True, False]


def test_starting_keeps_the_permission_mode_unless_it_forbids_changes(planned):
    opened, _seen = planned
    opened.service.set_execution_policy(permission_mode="plan")
    _finish(opened.service, opened.service.start_plan("Carry out the plan."))
    authorization = opened.runtime.session_state.authorization
    assert (authorization.interaction_mode, authorization.permission_mode) == ("agent", "default")


def test_the_same_start_sent_twice_runs_once(planned):
    opened, seen = planned
    first = opened.service.start_plan("Carry out the plan.", "again")
    opened.service.start_plan("Carry out the plan.", "again")
    _finish(opened.service, first)
    assert len(_ends(seen)) == 2


def test_there_is_nothing_to_start_without_a_plan(planned):
    opened, _seen = planned
    opened.runtime.session_state.plan_manager.reset()
    with pytest.raises(SessionServiceError, match="no plan"):
        opened.service.start_plan("Carry out the plan.")
    assert opened.runtime.session_state.authorization.interaction_mode == "plan"


def test_the_console_says_how_to_start_and_starts(terminal):
    terminal.opened.service.set_execution_policy(interaction_mode="plan")
    _finish(terminal.opened.service, terminal.opened.service.submit("plan it"))
    terminal.wait(lambda: "/start carries it out" in terminal.output.getvalue(), "the hint")
    terminal.output.truncate(0)
    assert terminal.controller._dispatch_control("/start acceptEdits")
    terminal.wait(lambda: "answered" in terminal.output.getvalue(), "the work")
    shown = terminal.output.getvalue()
    assert "Carry out the plan." in shown and "/start" not in shown
    assert terminal.opened.runtime.session_state.plan_manager.status == "completed"


@pytest.mark.anyio
async def test_the_tui_starts_the_plan(tui):
    tui.service.set_execution_policy(interaction_mode="plan")
    async with tui.run_test(size=(100, 40)) as pilot:
        await _say(pilot, "plan it")
        await _until(pilot, lambda: _count(tui, "/start carries it out"), "the hint")
        await _say(pilot, "/start")
        await _until(pilot, lambda: tui.rt.session_state.plan_manager.status == "completed", "the work")
        assert _count(tui, "Carry out the plan.") == 1
        assert tui.rt.session_state.authorization.interaction_mode == "agent"


def test_a_plan_in_another_process_can_be_started(tmp_path, model):
    root = tmp_path / "shared"
    root.mkdir()
    owner, guest = (SessionDirectory(root, operations=session_operations) for _ in range(2))
    try:
        opened = owner.open(environment="local", interaction_broker=InteractionHub())
        opened.service.set_execution_policy(interaction_mode="plan")
        _finish(opened.service, opened.service.submit("plan it"))
        joined = guest.open(resume=opened.session_id, interaction_broker=InteractionHub())
        assert joined.attached
        _finish(opened.service, joined.service.start_plan("Carry out the plan.", permission_mode="acceptEdits"))
        assert opened.runtime.session_state.plan_manager.status == "completed"
        assert opened.runtime.session_state.authorization.permission_mode == "acceptEdits"
    finally:
        guest.shutdown()
        owner.shutdown()
