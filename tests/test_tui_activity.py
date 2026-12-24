"""What the terminal interface says while Wright works and when a turn ends."""

import time
from datetime import datetime, timedelta, timezone

import pytest

from wright.application.session_runtime.publisher import EventPublisher
from wright.domain.model.tool import ToolCall, ToolResult
from wright.interfaces.rendering.activity import duration_text
from wright.interfaces.rendering.subscriber import RendererEventSubscriber
from wright.interfaces.tui.activity import activity_text
from wright.interfaces.tui.renderer import TUIRenderer


class Target:
    def __init__(self):
        self.messages = []

    def post_message(self, message):
        self.messages.append(message)


@pytest.fixture
def turn():
    renderer, target = TUIRenderer(), Target()
    renderer.attach(target)
    publisher = EventPublisher(project_id="p", session_id="s")
    publisher.add_listener(RendererEventSubscriber(renderer))
    publisher.publish("turn.started", {"prompt": "hi"}, turn_id="t")
    yield renderer, publisher, target
    renderer.detach()


def said(renderer, execution="running", after=0.0):
    return activity_text(renderer, execution, time.monotonic() + after)


@pytest.mark.parametrize(("seconds", "text"), [(0, "0s"), (59.9, "59s"), (65, "1m 05s"), (3_720, "1h 02m")])
def test_durations(seconds, text):
    assert duration_text(seconds) == text


def test_it_names_what_goes_on_and_for_how_long(turn):
    renderer, _publisher, _target = turn
    assert said(renderer, after=12.2) == "Thinking…  ·  12s"
    first, second = (ToolCall("shell", {"command": command}, command) for command in ("make", "ls"))
    renderer.on_tool_call(first)
    renderer.on_tool_call(second)
    assert said(renderer).startswith("shell · $ ls  +1 more")
    renderer.on_tool_result(second, ToolResult.success({}))
    assert said(renderer).startswith("shell · $ make  ·")
    renderer.on_tool_result(first, ToolResult.success({}))
    renderer.on_content_delta("The")
    assert said(renderer).startswith("Writing…")
    assert said(renderer, "cancelling").startswith("Stopping…")
    assert said(renderer, "idle") == ""


def test_a_stopped_turn_says_so_once_it_ended(turn):
    renderer, publisher, _target = turn
    renderer.on_tool_call(ToolCall("shell", {"command": "sleep 9"}, "a"))
    publisher.publish("turn.cancelled", {}, turn_id="t")
    assert renderer.notices == ["Stopped."]
    assert renderer.turn_started is None and renderer.running_tools() == []


def test_a_turn_ends_with_its_time_and_tokens(turn):
    renderer, publisher, target = turn
    renderer.turn_started -= 65
    usage = {"prompt_tokens": 20_000, "completion_tokens": 500, "total_tokens": 20_500}
    publisher.publish("usage.task", usage, turn_id="t")
    assert target.messages[-1].summary == "1m 05s  ·  20.5k tokens"
    publisher.publish("turn.completed", {}, turn_id="t")
    publisher.publish("usage.task", usage)  # of a background agent, between turns
    assert target.messages[-1].summary == "20.5k tokens"


def test_a_session_shown_midway_keeps_its_time():
    renderer = TUIRenderer()
    started = datetime.now(timezone.utc) - timedelta(seconds=90)
    renderer.on_rejoin(None, {"active_turn": {"started_at": started.isoformat(), "timeline": []}})
    assert said(renderer).endswith("1m 30s")
