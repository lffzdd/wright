"""A terminal session calls for the person when a turn ends or needs them."""

import asyncio
from types import SimpleNamespace

import pytest
from textual import events

from wright.application.session_runtime.publisher import EventPublisher
from wright.interfaces.rendering.attach import attach_renderer
from wright.interfaces.rendering.notify import (
    LONG_TURN_SECONDS,
    TurnNotifier,
    notification_sequence,
)
from wright.interfaces.rendering.silent import SilentRenderer
from wright.interfaces.tui.app import WrightTUI
from wright.interfaces.tui.renderer import TUIRenderer

_ITERM = {"TERM_PROGRAM": "iTerm.app"}


@pytest.mark.parametrize("method, environment, expected", [
    ("auto", _ITERM, "\x1b]9;Wright: Fixed it\a"),
    ("auto", {"TERM": "xterm-kitty"}, "\x1b]9;Wright: Fixed it\a"),
    ("auto", {"TERM_PROGRAM": "Apple_Terminal"}, "\a"),
    ("auto", {**_ITERM, "TMUX": "/tmp/tmux"}, "\a"),
    ("bell", _ITERM, "\a"),
    ("off", _ITERM, ""),
])
def test_the_terminal_gets_what_it_understands(method, environment, expected):
    assert notification_sequence("Fixed\nit", method, environment) == expected


def test_the_text_cannot_end_the_sequence_and_is_cut():
    sequence = notification_sequence("a\x1b]0;title\a\x9c" + "x" * 500, "auto", _ITERM)
    assert sequence.count("\a") == 1 and sequence.count("\x1b") == 1 and "\x9c" not in sequence
    assert len(sequence) < 150


class _Session:
    def __init__(self, in_view):
        self.sent, self.now = [], 100.0
        self.publisher = EventPublisher(project_id="local", session_id="one")
        renderer = SilentRenderer()
        renderer.notifier = TurnNotifier(
            self.sent.append, in_view=lambda: in_view, environment=_ITERM, clock=lambda: self.now,
        )
        attach_renderer(self.publisher, renderer)

    def turn(self, seconds, end="turn.completed", **payload):
        self.publisher.publish("turn.started", {"prompt": "x"})
        self.publisher.publish("content.final", {"content": "Child", "agent_depth": 1})
        self.publisher.publish("content.final", {"content": "Fixed it"})
        self.now += seconds
        self.publisher.publish(end, payload)


@pytest.mark.parametrize("in_view, seconds, called", [
    (True, 900, False), (False, 1, True), (None, 1, False), (None, LONG_TURN_SECONDS, True),
])
def test_a_finished_turn_calls_only_a_person_who_looks_elsewhere(in_view, seconds, called):
    session = _Session(in_view)
    session.turn(seconds)
    assert session.sent == (["\x1b]9;Wright: Fixed it\a"] if called else [])


def test_a_stopped_turn_is_silent_and_a_failed_one_is_not():
    session = _Session(False)
    session.turn(60, "turn.cancelled")
    assert session.sent == []
    session.turn(60, "turn.failed", error="x")
    assert session.sent == ["\x1b]9;Wright: The turn failed\a"]


@pytest.mark.parametrize("in_view, calls", [(True, 0), (False, 2), (None, 2)])
def test_a_request_calls_the_person(in_view, calls):
    session = _Session(in_view)
    # A subagent's request waits for the person just the same.
    session.publisher.publish("interaction.requested", {
        "request_id": "a", "kind": "permission", "tool_name": "shell", "agent_depth": 1,
    })
    session.publisher.publish("interaction.requested", {"request_id": "b", "kind": "ask_user", "question": "Which one?"})
    assert session.sent == ["\x1b]9;Wright: Needs your approval: shell\a", "\x1b]9;Wright: Has a question: Which one?\a"][:calls]


class _App(WrightTUI):
    def _seed_history(self, view=None) -> None:
        pass

    def _refresh_status(self) -> None:
        pass


def test_the_tui_follows_the_focus_of_the_terminal():
    async def run():
        renderer = TUIRenderer()
        app = _App(SimpleNamespace(renderer=renderer))
        app.notify_with("bell")
        async with app.run_test() as pilot:
            written = []
            app._driver.write = written.append
            publisher = EventPublisher(project_id="local", session_id="one")
            attach_renderer(publisher, renderer)
            for change, bells in ((events.AppBlur(), 1), (events.AppFocus(), 1)):
                app.post_message(change)
                await pilot.pause()
                publisher.publish("turn.started", {"prompt": "x"})
                publisher.publish("turn.completed", {})
                await pilot.pause()
                assert written.count("\a") == bells

    asyncio.run(run())
