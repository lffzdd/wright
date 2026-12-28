import errno
import threading
import time

import pytest

from wright.application.session_runtime.events import (
    EventScope,
    SessionEvents,
    UiEventEnvelope,
)
from wright.application.session_runtime.publisher import (
    EventPublisher,
    open_session_events,
)
from wright.domain.model.tool import ToolCall, ToolResult
from wright.interfaces.interaction import InteractionBroker
from wright.interfaces.rendering.subscriber import RendererEventSubscriber


def test_open_session_events_needs_no_renderer():
    session = type("Session", (), {"session_id": "child"})()
    events = open_session_events(session)
    events.on_system_notice("background")
    recorded = events.publisher.retained_events()
    assert events.publisher.project_id == "local"
    assert events.publisher.session_id == "child"
    assert recorded[-1].type == "system.notice"
    assert recorded[-1].payload["text"] == "background"


def test_ui_event_json_round_trip_and_unknown_rejection():
    publisher = EventPublisher(project_id="project", session_id="session")
    original = publisher.publish("content.final", {"content": "done"})

    restored = UiEventEnvelope.from_dict(original.to_dict())

    assert restored == original
    unknown = original.to_dict()
    unknown["type"] = "future.event"
    with pytest.raises(ValueError, match="unknown"):
        UiEventEnvelope.from_dict(unknown)


def test_event_sequence_and_replay_boundary():
    publisher = EventPublisher(
        project_id="project", session_id="session", max_events=2_000
    )
    for index in range(2_005):
        publisher.publish("content.delta", {"piece": str(index)})

    replay = publisher.replay(publisher.stream_id, 5)
    assert replay is not None
    assert replay[0].seq == 6
    assert replay[-1].seq == 2_005
    assert publisher.replay(publisher.stream_id, 4) is None
    assert publisher.replay("old-stream", 2_005) is None


def test_tool_events_merge_by_stable_call_id():
    publisher = EventPublisher(project_id="project", session_id="session")
    renderer = SessionEvents(publisher)
    first = ToolCall("read", {"file": "a"}, "call-a")
    second = ToolCall("search", {"query": "x"}, "call-b")

    renderer.on_tool_call(first)
    renderer.on_tool_call(second)
    renderer.on_tool_phase(first, "awaiting_approval")
    renderer.on_tool_phase(first, "running")
    renderer.on_tool_output("call-a", "one")
    renderer.on_tool_result(second, ToolResult.success({"count": 2}))

    events = publisher.retained_events()
    assert [event.payload["call_id"] for event in events] == [
        "call-a", "call-b", "call-a", "call-a", "call-a", "call-b"
    ]
    assert [event.type for event in events[:4]] == [
        "tool.planned", "tool.planned", "tool.awaiting_approval", "tool.running"
    ]


def test_tool_finished_without_ok_defaults_to_succeeded():
    publisher = EventPublisher(project_id="project", session_id="session")
    renderer = SessionEvents(publisher)
    publisher.publish("turn.started", {"prompt": "go"}, turn_id="turn-1")
    call = ToolCall("read", {"file": "a"}, "call-a")
    renderer.on_tool_call(call)
    renderer.on_tool_phase(call, "running")
    publisher.publish("tool.finished", {
        "call_id": call.id,
        "name": call.name,
        "arguments": call.arguments,
        "data": "ok",
    })
    tool = next(
        item
        for item in publisher.display.view()["active_turn"]["tools"]
        if item["call_id"] == call.id
    )
    assert tool["phase"] == "succeeded"


def test_interaction_broker_accepts_only_first_answer_and_closes_fail_closed():
    publisher = EventPublisher(project_id="project", session_id="session")
    broker = InteractionBroker(publisher)
    result: list[object] = []
    thread = threading.Thread(
        target=lambda: result.append(broker.request("permission", {"tool_name": "write"}))
    )
    thread.start()
    deadline = time.monotonic() + 10
    while not broker.snapshot() and time.monotonic() < deadline:
        time.sleep(0.005)
    request_id = broker.snapshot()[0]["request_id"]

    assert broker.resolve(request_id, "allow_once") is True
    allowed = [event for event in publisher.retained_events() if event.type == "interaction.resolved"][-1]
    assert allowed.payload["status"] == "approved"
    assert allowed.payload["choice"] == "allow_once"
    assert broker.resolve(request_id, "deny") is False
    thread.join(timeout=1)
    assert result == ["allow_once"]

    cancelled: list[object] = []
    thread = threading.Thread(
        target=lambda: cancelled.append(broker.request("ask_user", {"question": "?"}))
    )
    thread.start()
    deadline = time.monotonic() + 10
    while not broker.snapshot() and time.monotonic() < deadline:
        time.sleep(0.005)
    broker.close()
    thread.join(timeout=1)
    assert cancelled == [None]
    resolved = [event for event in publisher.retained_events() if event.type == "interaction.resolved"]
    assert resolved[-1].payload["cancelled"] is True


def test_interaction_broker_keeps_transport_request_id_distinct_from_tool_call_id():
    publisher = EventPublisher(project_id="project", session_id="session")
    broker = InteractionBroker(publisher)
    result: list[object] = []
    thread = threading.Thread(
        target=lambda: result.append(
            broker.request("permission", {"request_id": "tool-call-1", "tool_name": "write"})
        )
    )
    thread.start()
    deadline = time.monotonic() + 10
    while not broker.snapshot() and time.monotonic() < deadline:
        time.sleep(0.005)
    request_id = broker.snapshot()[0]["request_id"]

    assert request_id != "tool-call-1"
    requested = [
        event for event in publisher.retained_events()
        if event.type == "interaction.requested"
    ][-1]
    assert requested.payload["request_id"] == request_id
    assert broker.resolve(request_id, "allow_once") is True
    thread.join(timeout=1)
    assert result == ["allow_once"]


def test_child_events_share_the_bus_without_entering_the_root_transcript(monkeypatch):
    monkeypatch.setattr("wright.interfaces.i18n.locale._current", "en")

    class Sink:
        def __init__(self) -> None:
            self.deltas: list[str] = []
            self.notices: list[str] = []
            self.agent_events: list[dict] = []

        def on_content_delta(self, piece: str) -> None:
            self.deltas.append(piece)

        def on_system_notice(self, text: str, *, code: str = "", params: dict | None = None) -> None:
            self.notices.append(text)

        def on_agent_event(self, event: dict) -> None:
            self.agent_events.append(event)

    publisher = EventPublisher(project_id="project", session_id="session")
    sink = Sink()
    publisher.add_listener(RendererEventSubscriber(sink))
    root = SessionEvents(publisher)
    child = SessionEvents(
        publisher, scope=EventScope(depth=1, task_id="task-1"),
    )

    child.on_tool_call(ToolCall("read", {"file": "unreported"}, "call-0"))
    publisher.publish("task.updated", {"task_id": "task-1", "task": "look at a", "status": "running", "depth": 1})
    root.on_content_delta("root")
    child.on_content_delta("child draft")
    child.on_tool_call(ToolCall("read", {"file": "a"}, "call-1"))
    child.on_final("done")

    assert sink.deltas == ["root"]
    assert sink.notices == []
    assert [event["doing"] for event in sink.agent_events] == ["", "read a"]
    publisher.publish("task.updated", {"task_id": "task-1", "task": "look at a", "status": "completed", "depth": 1})
    child.on_tool_call(ToolCall("read", {"file": "late"}, "call-2"))
    assert [event["status"] for event in sink.agent_events] == ["running", "running", "completed"]
    assert sink.agent_events[-1]["doing"] == ""
    child_events = [
        event for event in publisher.retained_events()
        if event.payload.get("agent_task_id") == "task-1"
    ]
    assert {event.payload["agent_depth"] for event in child_events} == {1}
    assert all(event.payload.get("agent_depth", 0) == 0 for event in publisher.retained_events() if event.type == "content.delta" and event.payload.get("piece") == "root")


def test_terminal_transcript_notes_a_message_delivered_mid_turn(monkeypatch):
    monkeypatch.setattr("wright.interfaces.i18n.locale._current", "en")
    notices: list[str] = []
    sink = type("Sink", (), {"on_system_notice": lambda self, text, **_: notices.append(text)})()
    publisher = EventPublisher(project_id="project", session_id="session")
    publisher.add_listener(RendererEventSubscriber(sink))

    publisher.publish("turn.interjected", {"command_id": "c2", "prompt": "skip B\nand do C", "message_index": 4})

    assert notices == ["Delivered to the running turn: skip B and do C"]


def test_a_terminal_that_is_gone_does_not_stop_the_work():
    """Closed while something is drawn, it refuses the rest. The turn goes on for whoever comes back."""
    class Gone:
        def on_content_delta(self, _piece):
            raise OSError(errno.EIO, "Input/output error")

    publisher = EventPublisher(project_id="p", session_id="s")
    publisher.add_listener(RendererEventSubscriber(Gone()))
    heard = []
    publisher.add_listener(heard.append)

    publisher.publish("content.delta", {"piece": "half"})

    assert [event.type for event in heard] == ["content.delta"]


def test_a_merge_does_not_say_again_that_the_subagent_ended():
    drawn = []
    sink = type("Sink", (), {"on_agent_event": lambda self, event: drawn.append((event["status"], event["rounds"]))})()
    publisher = EventPublisher(project_id="p", session_id="s")
    publisher.add_listener(RendererEventSubscriber(sink))
    report = {"type": "agent_task", "task_id": "a1", "status": "completed", "rounds": 1, "worktree": "/w"}
    for changes in ({}, {"worktree": ""}, {"status": "running", "rounds": 2}, {"rounds": 2}):
        publisher.publish("task.updated", {**report, **changes})
    assert drawn == [("completed", 1), ("running", 2), ("completed", 2)]
