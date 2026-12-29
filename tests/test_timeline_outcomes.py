"""Failed and cancelled turns stay visible where they happened."""

import subprocess
import time
from threading import Event
from types import SimpleNamespace

import pytest

from tests.responses import event, response
from wright.application.composition.agent_factory import create_agent
from wright.application.session.dispatch import _publish_turn_terminal
from wright.application.session.history_projection import project_history
from wright.application.session_runtime.publisher import EventPublisher
from wright.application.workspace.journal import SessionChangeJournal
from wright.application.workspace.timeline import (
    last_turn_changes,
    last_turn_patch,
    project_timeline,
    run_result_fields,
)
from wright.domain.model.attachment import AttachmentRecord
from wright.domain.model.llm.usage import UsageRecord
from wright.domain.model.session import Session
from wright.domain.model.session.moved import SESSION_MOVED_SOURCE, moved_message
from wright.domain.model.tool import ToolAccess, ToolCall, ToolResult
from wright.domain.model.tool_definition import Tool
from wright.interfaces.session_handle import _tool_state


def _turn(session, prompt, answer=None):
    session.begin_user_turn(prompt)
    session.append_user_message(prompt)
    if answer is not None:
        session.append_message({"role": "assistant", "content": answer}, source="model")


def test_a_message_keeps_its_images_in_the_saved_conversation(tmp_path):
    session = Session.create("goal", tmp_path)
    session.attachments["att-1"] = AttachmentRecord(
        "att-1", "shot.png", "image/png", 10, "0" * 64, width=1, height=1, storage_path="somewhere/att-1.png",
    )
    _turn(session, "look", answer="seen")
    session.message_records[0].message["attachments"] = ["att-1", "gone"]

    [asked, answered] = [item for item in project_timeline(session) if item["kind"] == "text"]
    assert [(image["id"], image["filename"]) for image in asked["attachments"]] == [("att-1", "shot.png")]
    assert "storage_path" not in asked["attachments"][0] and "attachments" not in answered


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


def test_a_move_after_a_turn_leaves_its_totals_with_the_answer(tmp_path):
    session = Session.create("goal", tmp_path)
    _turn(session, "first", answer="done")
    session.mark_completed()
    note = moved_message("worktree", tmp_path, tmp_path / "tree", branch="wright/s", carried=True)
    session.append_message({"role": "user", "content": note}, source=SESSION_MOVED_SOURCE)

    [_asked, answered, moved] = project_timeline(session)
    assert (moved["kind"], moved["environment"], moved["branch"]) == ("moved", "worktree", "wright/s")
    assert "turn_elapsed_ms" in answered and "turn_elapsed_ms" not in moved


def _answered(session, prompt, tokens):
    session.begin_user_turn(prompt)
    session.append_user_message(prompt)
    turn = session.record_assistant_turn(f"to {prompt}", {"final_answer": prompt}, "final")
    session.record_usage_for_turn(turn, UsageRecord(prompt_tokens=tokens, completion_tokens=1, total_tokens=tokens + 1))
    session.mark_completed()


def _tokens(session, **options):
    return {
        item["text"]: item["turn_usage"]["input_tokens"]
        for item in project_timeline(session, **options) if "turn_usage" in item
    }


def test_totals_stay_with_their_turn_while_a_new_one_starts(tmp_path):
    session = Session.create("goal", tmp_path)
    _answered(session, "first", 100)
    _answered(session, "second", 200)
    # The run is there before its message: a page that opens now must not move the totals up by one.
    session.begin_user_turn("third")
    expected = {"to first": 100, "to second": 200}
    assert _tokens(session) == expected
    assert _tokens(session, live_turn={"message_index": len(session.message_records), "timeline": []}) == expected
    session.append_user_message("third")
    assert _tokens(session) == expected


def test_a_failed_turn_keeps_its_place_while_a_new_one_starts(tmp_path):
    session = Session.create("goal", tmp_path)
    _turn(session, "first")
    session.mark_failed(error="no answer")
    session.begin_user_turn("second")
    assert [(item["kind"], item["text"]) for item in project_timeline(session)] == [("text", "first"), ("status", "no answer")]


def test_a_turn_refused_before_it_was_written_down_moves_no_totals(tmp_path):
    session = Session.create("goal", tmp_path)
    _answered(session, "first", 100)
    _answered(session, "second", 200)
    session.begin_user_turn("refused")
    session.mark_failed(error="A lifecycle hook rejected the request")
    assert _tokens(session) == {"to first": 100, "to second": 200}
    # Its time is not that of the turn it is shown after.
    assert "turn_elapsed_ms" not in project_timeline(session)[-1]
    assert [item["text"] for item in project_timeline(session)][-1] == "A lifecycle hook rejected the request"
    _answered(session, "third", 300)
    assert _tokens(session) == {"to first": 100, "to second": 200, "to third": 300}
    texts = [item["text"] for item in project_timeline(session)]
    assert texts[4:6] == ["A lifecycle hook rejected the request", "third"]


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


def test_publish_turn_terminal_sends_the_ids_the_timeline_shows_for_this_turn(tmp_path):
    session = Session.create("goal", tmp_path)
    _turn(session, "earlier", "old answer")
    session.begin_user_turn("prompt")
    user_id = session.append_user_message("prompt")
    session.append_message({"role": "assistant", "content": "", "tool_calls": []}, source="model")
    first = session.append_message({"role": "assistant", "content": "first"}, source="model")
    extra = session.append_message({"role": "user", "content": "also"}, source="user_interjection")
    second = session.append_message({"role": "assistant", "content": "second"}, source="model")
    session.mark_completed()
    publisher = EventPublisher(project_id="project", session_id="session")
    _publish_turn_terminal(SimpleNamespace(
        session_state=session, publisher=publisher, cancellation_event=Event(),
    ), "cmd-1", "turn-1")
    sent = publisher.retained_events()[-1].payload["message_ids"]
    shown = [
        item["id"] for item in project_timeline(session)
        if item.get("kind") == "text" and item["id"] in {user_id, first, extra, second}
    ]
    assert sent == [
        {"id": user_id, "role": "user"}, {"id": first, "role": "assistant"},
        {"id": extra, "role": "user"}, {"id": second, "role": "assistant"},
    ]
    assert [entry["id"] for entry in sent] == shown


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


class _ScriptLLM:
    context_limit = 128_000

    def __init__(self, script):
        self.script = list(script)

    def __call__(self, messages, **kwargs):
        del messages, kwargs
        yield event(content=self.script.pop(0))


def test_a_tool_card_gets_how_long_the_tool_itself_ran(tmp_path):
    def slow(args, runtime):
        del args, runtime
        time.sleep(0.05)
        return ToolResult.success("done")

    tool = Tool(
        name="slow", description="Wait a little", parameters={"type": "object", "properties": {}}, call=slow,
        access_descriptor=lambda args: ToolAccess.internal_read(),
    )
    llm = _ScriptLLM([response(calls=[{"name": "slow", "arguments": {}}]), response(content="finished")])
    session = Session.create("timed", tmp_path)
    create_agent(llm, [tool], session).run("wait")

    item = next(item for item in project_timeline(session) if item.get("name") == "slow")
    assert item["duration_ms"] is not None and 40 <= item["duration_ms"] < 5_000


def test_a_turn_cut_off_with_its_process_is_not_shown_as_done(tmp_path):
    session = Session.create("goal", tmp_path)
    _turn(session, "first", answer="Partly there.")

    assert not [item for item in project_timeline(session) if item["kind"] == "status"]
    last = project_timeline(session, stopped=True)[-1]
    assert (last["kind"], last["status"]) == ("status", "interrupted")

    session.mark_completed()
    assert not [item for item in project_timeline(session, stopped=True) if item["kind"] == "status"]


def test_steps_are_counted_once_for_all_finished_runs(tmp_path):
    class Counted(list):
        reads = 0

        def __iter__(self):
            self.reads += 1
            return super().__iter__()

    def reads(turns):
        session = Session.create("goal", tmp_path)
        for number in range(turns):
            session.begin_user_turn(f"ask {number}")
            session.append_user_message(f"ask {number}")
            session.record_assistant_turn("done", {"final_answer": "done"}, "final")
            session.mark_completed()
        session.turns = Counted(session.turns)
        rounds = [item["model_turns"] for item in project_timeline(session) if "model_turns" in item]
        assert rounds == [1] * turns
        return session.turns.reads

    assert reads(3) == reads(30)


def test_what_woke_the_agent_stands_between_its_answers(tmp_path):
    session = Session.create("goal", tmp_path)
    _turn(session, "start it", answer="The server runs.")
    session.append_message({"role": "user", "content": "{}"}, source="runtime_event")
    session.append_message({"role": "assistant", "content": "That was the old one."}, source="model")
    shown = [(item["kind"], item["text"]) for item in project_timeline(session)][1:]
    assert shown == [("text", "The server runs."), ("wake", ""), ("text", "That was the old one.")]


def _call(session, call_id):
    call = ToolCall("shell", {"command": "true"}, call_id)
    session.record_assistant_turn("", {}, "tool_calls", tool_calls=[call])


def test_a_turn_lists_what_it_left_changed_commands_included(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    root = tmp_path / "project"
    root.mkdir()
    (root / "notes.txt").write_text("one\n")
    (root / "notes.db").write_bytes(b"\0old")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    session = Session.create("goal", root)
    journal = SessionChangeJournal(session)

    def edit(call_id, text):
        before = (root / "notes.txt").read_text()
        (root / "notes.txt").write_text(text)
        journal.note_text(root / "notes.txt", before=before, after=text, existed=True, call_id=call_id, tool_name="edit")

    session.begin_user_turn("first")
    session.append_user_message("first")
    for call_id in ("e1", "e2", "c1"):
        _call(session, call_id)
    edit("e1", "one\ntwo\nthree\n")
    edit("e2", "one\ntwo\n")
    held = journal.capture()
    (root / "notes.db").write_bytes(b"\0new")
    (root / "made.txt").write_text("made\n")
    journal.commit_capture(held, call_id="c1", tool_name="shell")
    # The newest turn's own list, for reading: a text file brings its diff.
    listed = {row["path"]: row for row in last_turn_changes(session)["changes"]}
    assert set(listed) == {"made.txt", "notes.db", "notes.txt"}
    assert "+two" in listed["notes.txt"]["patch"] and "+three" not in listed["notes.txt"]["patch"]
    assert "patch" not in listed["notes.db"]
    assert last_turn_patch(session, "notes.txt")["patch"] == listed["notes.txt"]["patch"]
    session.mark_completed()
    session.begin_user_turn("second")
    session.append_user_message("second")
    session.record_assistant_turn("nothing to do", {"final_answer": "nothing to do"}, "final")
    assert last_turn_changes(session)["changes"] == []
    session.mark_completed()

    stamped = [item for item in project_timeline(session) if "turn_elapsed_ms" in item]
    assert "turn_changes" not in stamped[1]
    # Net lines: what the second edit took back does not count.
    assert stamped[0]["turn_changes"] == {
        "count": 3, "additions": 2, "deletions": 0,
        "files": [
            # Edited by the agent itself, so before what its command wrote.
            {"path": "notes.txt", "kind": "modify", "additions": 1, "deletions": 0},
            {"path": "made.txt", "kind": "add", "additions": 1, "deletions": 0},
            {"path": "notes.db", "kind": "modify", "additions": 0, "deletions": 0, "binary": True},
        ],
    }
