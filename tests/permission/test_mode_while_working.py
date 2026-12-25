"""Changing what runs without asking while a turn is going on."""

from __future__ import annotations

import threading
from uuid import uuid4

import pytest

from tests.permission import test_start_permissions as starting
from tests.responses import response
from wright.application.permission.service import PermissionConflict, _mode_allows
from wright.application.session.controls import apply_control, interpret_control
from wright.application.session_runtime.errors import SessionServiceError

start = starting.start


class Asked:
    """A session whose model writes a file, stopped at the question about it."""

    def __init__(self, start, session, *files: str) -> None:
        self.session, self.service, self.ended = session, session.service, threading.Event()
        self.question = threading.Event()
        start.model.replies = [
            *(response(calls=[{"name": "write", "arguments": {"file": name, "content": "x"}}]) for name in files),
            response(content="done"),
        ]
        session.publisher.add_listener(self._see)
        self.service.submit("go", uuid4().hex)
        assert self.question.wait(10)

    def _see(self, event) -> None:
        if event.type in starting._ENDS:
            self.ended.set()
        elif event.type == "interaction.requested":
            self.request_id = event.payload["request_id"]
            self.question.set()

    def answer(self, choice: str) -> None:
        self.service.respond_interaction(uuid4().hex, self.request_id, choice)
        assert self.ended.wait(10) and self.session.runtime.agent_idle.wait(10)


@pytest.fixture
def session(start):
    opened = starting._open(start("--permission-mode", "default"))
    opened.start = start
    return opened


def test_a_looser_mode_takes_effect_in_the_same_turn(session):
    asked = Asked(session.start, session, "a.txt", "b.txt")
    session.service.set_execution_policy(permission_mode="acceptEdits")
    asked.answer("allow_once")
    # The answer still counts, and the second file is not asked about.
    assert (session.start.project / "a.txt").exists() and (session.start.project / "b.txt").exists()


def test_what_a_person_approves_holds_in_a_stricter_mode(session):
    outside = session.start.project.parent / "outside.txt"
    session.service.set_execution_policy(permission_mode="acceptEdits")
    asked = Asked(session.start, session, str(outside))
    session.service.set_execution_policy(permission_mode="default")
    asked.answer("allow_once")
    assert outside.exists()


@pytest.mark.parametrize("change", [
    {"permission_mode": "plan"}, {"interaction_mode": "plan"}, {"execution_mode": "host"},
])
def test_what_the_turn_is_about_waits_until_it_is_over(session, change):
    asked = Asked(session.start, session, "a.txt")
    with pytest.raises(SessionServiceError) as failure:
        session.service.set_execution_policy(**change)
    assert failure.value.display_code == "error.mode_busy"
    asked.answer("deny")


def test_started_work_ends_only_in_plan(session):
    permissions, state = session.runtime.permissions, session.runtime.session_state
    permissions.set_modes(state, permission_mode="bypass")
    baseline = permissions.snapshot(state)
    started = permissions.execution_guard(state, baseline)
    decided = permissions.execution_guard(state, baseline, started=False)
    permissions.set_modes(state, permission_mode="default")
    started()
    with pytest.raises(PermissionConflict):
        decided()
    permissions.set_modes(state, permission_mode="plan")
    with pytest.raises(PermissionConflict):
        started()


def test_what_only_a_freer_mode_let_through_does_not_start():
    assert _mode_allows("bypass", "acceptEdits", False)
    assert not _mode_allows("acceptEdits", "auto", False)
    assert not _mode_allows("default", "acceptEdits", False)


def test_a_session_is_renamed_with_a_command(session):
    renamed = apply_control(session.service, interpret_control("/rename Parser fixes"))
    assert renamed == {"title": "Parser fixes", "renamed": True}
    assert apply_control(session.service, interpret_control("/rename")) == {"title": "Parser fixes"}
    assert interpret_control("/clear").name == "new"
