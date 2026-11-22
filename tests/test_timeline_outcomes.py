"""Failed and cancelled turns stay visible where they happened."""

from threading import Event
from types import SimpleNamespace

import pytest

from wright.application.session.dispatch import _publish_turn_terminal
from wright.application.session.history_projection import project_history
from wright.application.session_runtime.publisher import EventPublisher
from wright.application.workspace.timeline import project_timeline, run_result_fields
from wright.domain.model.llm.usage import UsageRecord
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolCall
from wright.interfaces.web.runtime_manager import _tool_state


def _turn(session, prompt, answer=None):
    session.begin_user_turn(prompt)
    session.append_user_message(prompt)
    if answer is not None:
        session.append_message({"role": "assistant", "content": answer}, source="model")


def test_outcomes_are_placed_after_their_own_turn(tmp_path):
    session = Session.create("goal", tmp_path)
    _turn(session, "first")
    session.mark_failed(error="Model request failed (HTTP 400): bad")
    _turn(session, "second")
    session.mark_cancelled()
    _turn(session, "third", answer="done")
    session.mark_completed()

    kinds = [(item["kind"], item.get("role") or item.get("status"), item.get("text", "")) for item in project_timeline(session)]
    assert kinds == [
        ("text", "user", "first"),
        ("status", "failed", "Model request failed (HTTP 400): bad"),
        ("text", "user", "second"),
        ("status", "cancelled", ""),
        ("text", "user", "third"),
        ("text", "assistant", "done"),
    ]
    assert all(item.get("kind") != "status" or item.get("status") != "completed" for item in project_timeline(session))


def test_completed_run_stamps_elapsed_usage_and_rounds_on_the_last_item(tmp_path):
    session = Session.create("goal", tmp_path)
    session.begin_user_turn("prompt")
    session.append_user_message("prompt")
    turn = session.record_assistant_turn("done", {"final_answer": "done"}, "final")
    session.record_usage_for_turn(turn, UsageRecord(
        prompt_tokens=21000, completion_tokens=3900, total_tokens=24900, cost_usd=0.12,
    ))
    session.mark_completed()
    run = session.current_run()
    assert run is not None
    fields = run_result_fields(run, session)
    assert fields["model_turns"] == 1
    assert fields["turn_usage"]["input_tokens"] == 21000
    assert fields["turn_usage"]["output_tokens"] == 3900
    assert fields["turn_usage"]["cost_usd"] == 0.12
    assert fields["turn_elapsed_ms"] >= 0

    items = project_timeline(session)
    last = items[-1]
    assert last["kind"] == "text" and last["role"] == "assistant"
    assert last["turn_elapsed_ms"] == fields["turn_elapsed_ms"]
    assert last["turn_usage"] == fields["turn_usage"]
    assert last["model_turns"] == 1
    assert not any(item.get("kind") == "status" for item in items)


def test_publish_turn_terminal_includes_run_result_fields(tmp_path):
    session = Session.create("goal", tmp_path)
    session.begin_user_turn("prompt")
    session.append_user_message("prompt")
    turn = session.record_assistant_turn("done", {"final_answer": "done"}, "final")
    session.record_usage_for_turn(turn, UsageRecord(
        prompt_tokens=21000, completion_tokens=3900, total_tokens=24900, cost_usd=0.12,
    ))
    session.mark_completed()
    publisher = EventPublisher(project_id="project", session_id="session")
    _publish_turn_terminal(SimpleNamespace(
        session_state=session, publisher=publisher, cancellation_event=Event(),
    ), "cmd-1", "turn-1")
    event = publisher.retained_events()[-1]
    fields = run_result_fields(session.current_run(), session)
    assert event.type == "turn.completed"
    assert event.payload["turn_elapsed_ms"] == fields["turn_elapsed_ms"]
    assert event.payload["turn_usage"] == fields["turn_usage"]
    assert event.payload["model_turns"] == fields["model_turns"]


def test_failed_run_stamps_result_fields_on_the_status_item(tmp_path):
    session = Session.create("goal", tmp_path)
    session.begin_user_turn("prompt")
    session.append_user_message("prompt")
    turn = session.record_assistant_turn("partial", {"final_answer": "partial"}, "final")
    session.record_usage_for_turn(turn, UsageRecord(prompt_tokens=100, completion_tokens=20, total_tokens=120))
    session.mark_failed(error="boom")
    items = project_timeline(session)
    status = next(item for item in items if item.get("kind") == "status")
    assert status["status"] == "failed"
    assert status["turn_usage"]["input_tokens"] == 100
    assert status["model_turns"] == 1


@pytest.mark.parametrize(("status", "phase"), [
    ("pending", "planned"),
    ("planned", "planned"),
    ("awaiting_approval", "awaiting_approval"),
    ("running", "running"),
    ("succeeded", "succeeded"),
    ("failed", "failed"),
    ("timeout", "failed"),
    ("unknown", "unknown"),
    ("", "failed"),
    (None, "failed"),
])
def test_tool_phases_match_across_timeline_active_turn_and_history(tmp_path, status, phase):
    session = Session.create("goal", tmp_path)
    _turn(session, "read")
    call = ToolCall("read", {"path": "note.md"}, "call-1")
    session.record_assistant_turn("", {}, "tool_calls", [call])
    session.tool_executions[call.id].status = status
    run = session.active_run()
    session.mark_completed()

    tool = next(item for item in project_timeline(session) if item.get("call_id") == call.id)
    assert tool["phase"] == phase
    assert project_history(session, set(), {run.run_id})[0]["tools"][0]["phase"] == phase
    # An absent status on an active run still represents a planned invocation.
    active_phase = phase if status else "planned"
    assert _tool_state({"call_id": call.id, "status": status})["phase"] == active_phase
    assert _tool_state({"call_id": call.id, "phase": status})["phase"] == active_phase


def test_live_turn_without_an_index_keeps_persisted_history(tmp_path):
    session = Session.create("goal", tmp_path)
    _turn(session, "first", answer="kept")
    persisted = [item.get("text") for item in project_timeline(session)]
    for live in (
        None,
        {"timeline": [{"id": "live", "kind": "text", "text": "streaming"}]},
        {"message_index": True, "timeline": [{"id": "live", "kind": "text", "text": "streaming"}]},
    ):
        assert [item.get("text") for item in project_timeline(session, live_turn=live)] == persisted


def test_live_turn_replaces_only_the_indexed_suffix(tmp_path):
    session = Session.create("goal", tmp_path)
    _turn(session, "first", answer="kept")
    start = len(session.message_records)
    _turn(session, "second", answer="replaced")
    timeline = project_timeline(session, live_turn={
        "message_index": start,
        "timeline": [{"id": "live", "kind": "text", "role": "user", "text": "second", "order": start}],
    })
    assert [item.get("text") for item in timeline] == ["first", "kept", "second"]


def test_live_turn_index_zero_uses_session_boundary(tmp_path):
    session = Session.create("goal", tmp_path)
    _turn(session, "first", answer="kept")
    session.mark_completed()
    session.begin_user_turn("second")
    session.append_user_message("second")
    assert session.active_turn_start_message_index == 2
    timeline = project_timeline(session, live_turn={
        "message_index": 0,
        "timeline": [{"id": "live", "kind": "text", "role": "user", "text": "second", "order": 2}],
    })
    assert [item.get("text") for item in timeline] == ["first", "kept", "second"]
