"""Summary compaction: /compact, the automatic trigger, and what later requests start from."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from tests.responses import event, response
from wright.application.agent.compaction import (
    SUMMARY_SYSTEM,
    CompactionError,
    render_transcript,
)
from wright.application.agent.context import since_last_summary
from wright.application.composition.agent_factory import create_agent
from wright.application.workspace.context_usage import calibrate, context_used
from wright.application.workspace.timeline import project_timeline
from wright.domain.model.session import (
    COMPACT_SUMMARY_SOURCE,
    Session,
    compact_summary_message,
    compact_summary_text,
)
from wright.infrastructure.tools.file import read_file_tool


class ScriptLLM:
    def __init__(self, script, *, context_limit: int = 128_000):
        self.script = list(script)
        self.context_limit = context_limit
        self.seen_messages: list[list[dict]] = []

    def __call__(self, messages, **kwargs):
        del kwargs
        self.seen_messages.append(list(messages))
        yield event(content=self.script.pop(0))


def _final(answer: str):
    return response(content=answer, calls=[])


def _is_summary_request(messages: list[dict]) -> bool:
    return bool(messages) and messages[0].get("content") == SUMMARY_SYSTEM


def test_requests_start_from_the_latest_summary_and_keep_the_system_prompt(tmp_path):
    session = Session.create("since", tmp_path)
    session.append_message({"role": "system", "content": "SYSTEM"})
    session.append_message({"role": "user", "content": "old question"})
    session.append_message({"role": "assistant", "content": "old answer"})
    session.append_message({"role": "user", "content": compact_summary_message("first")},
                           source=COMPACT_SUMMARY_SOURCE)
    session.append_message({"role": "user", "content": "middle"})
    session.append_message({"role": "user", "content": compact_summary_message("second")},
                           source=COMPACT_SUMMARY_SOURCE)
    session.append_message({"role": "user", "content": "latest"})

    kept = [record.message["content"] for record in since_last_summary(session.message_records)]

    assert kept[0] == "SYSTEM"
    assert compact_summary_text(kept[1]) == "second"
    assert kept[2:] == ["latest"]


def test_the_transcript_is_plain_text_with_tool_calls_and_long_results_cut():
    transcript = render_transcript([
        {"role": "system", "content": "never shown"},
        {"role": "user", "content": "read the file"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "read", "arguments": '{"path": "a.py"}'}},
        ]},
        {"role": "tool", "tool_call_id": "c1", "content": "x" * 50_000},
    ])

    assert "never shown" not in transcript
    assert "[user]\nread the file" in transcript
    assert '[assistant calls read] {"path": "a.py"}' in transcript
    assert "characters cut" in transcript
    assert len(transcript) < 6_000


def test_compact_summarizes_and_the_next_request_starts_from_the_summary(tmp_path):
    llm = ScriptLLM([
        _final("first answer"),
        "SUMMARY: the user asked a first question",
        _final("second answer"),
    ])
    session = Session.create("manual", tmp_path)
    agent = create_agent(llm, [], session)
    agent.run("FIRST-QUESTION")

    result = agent.compact("keep the names")

    summary_request = llm.seen_messages[1]
    assert _is_summary_request(summary_request)
    assert "FIRST-QUESTION" in summary_request[1]["content"]
    assert "keep the names" in summary_request[1]["content"]
    assert result["summarized_messages"] >= 2

    agent.run("SECOND-QUESTION")
    request = json.dumps(llm.seen_messages[2], ensure_ascii=False)
    assert "SUMMARY: the user asked a first question" in request
    # The user's own words stay; what the model said is only in the summary.
    assert request.count("FIRST-QUESTION") == 1
    assert "first answer" not in request
    assert "SECOND-QUESTION" in request
    # The summarized records stay in the transcript.
    stored = json.dumps([record.message for record in session.message_records], ensure_ascii=False)
    assert "FIRST-QUESTION" in stored


def test_the_size_shown_follows_the_conversation_down_after_a_summary(tmp_path):
    session = Session.create("size", tmp_path)
    agent = create_agent(ScriptLLM([_final("a long story. " * 4_000), _final("ok"), "short summary"]), [], session)
    agent.run("tell me a story")
    agent.run("shorter")
    before = context_used(session)
    assert before > 10_000
    told = []
    agent._model_turn.ui.on_usage = lambda *_args, context_tokens=None: told.append(context_tokens)
    agent.compact()
    assert context_used(session) < before / 3
    assert told[-1] == context_used(session)


def test_the_size_shown_counts_from_what_the_provider_counted():
    session = SimpleNamespace(request_context_breakdown={"used": 900}, context_history=[
        {"estimated": 500, "actual": 400}, {"estimated": 800, "actual": 1_000}, {"estimated": 850},
    ])
    assert context_used(session) == calibrate(session.request_context_breakdown, session.context_history)["calibrated_used"]
    assert context_used(session) == 1_100
    assert context_used(SimpleNamespace(request_context_breakdown={}, context_history=[])) == 0


def test_compact_with_nothing_to_summarize_is_refused(tmp_path):
    agent = create_agent(ScriptLLM([]), [], Session.create("empty", tmp_path))

    with pytest.raises(CompactionError):
        agent.compact()


def test_an_empty_summary_leaves_the_conversation_as_it_was(tmp_path):
    llm = ScriptLLM([_final("first answer"), ""])
    session = Session.create("empty-summary", tmp_path)
    agent = create_agent(llm, [], session)
    agent.run("FIRST-QUESTION")
    count = len(session.message_records)

    with pytest.raises(CompactionError):
        agent.compact()

    assert len(session.message_records) == count


def test_a_request_past_the_summary_mark_is_summarized_first(tmp_path):
    llm = ScriptLLM([
        _final("first answer " + "y" * 6_000),
        "SUMMARY-OF-FIRST",
        _final("second answer"),
    ], context_limit=8_000)
    session = Session.create("auto", tmp_path)
    agent = create_agent(llm, [], session, summary_at=0.3)
    agent.run("FIRST-QUESTION")

    answer = agent.run("SECOND-QUESTION")

    assert answer == "second answer"
    assert _is_summary_request(llm.seen_messages[1])
    turn_request = json.dumps(llm.seen_messages[2], ensure_ascii=False)
    assert "SUMMARY-OF-FIRST" in turn_request
    assert "y" * 6_000 not in turn_request
    assert any(record.source == COMPACT_SUMMARY_SOURCE for record in session.message_records)


def test_a_failed_automatic_summary_sends_the_request_as_it_is(tmp_path):
    llm = ScriptLLM([
        _final("first answer " + "y" * 6_000),
        "",
        _final("second answer"),
    ], context_limit=8_000)
    session = Session.create("auto-fail", tmp_path)
    agent = create_agent(llm, [], session, summary_at=0.3)
    agent.run("FIRST-QUESTION")

    assert agent.run("SECOND-QUESTION") == "second answer"
    assert "FIRST-QUESTION" in json.dumps(llm.seen_messages[2], ensure_ascii=False)
    assert not any(record.source == COMPACT_SUMMARY_SOURCE for record in session.message_records)


def test_the_timeline_marks_where_the_conversation_was_summarized(tmp_path):
    session = Session.create("timeline", tmp_path)
    session.append_user_message("hello")
    session.append_message({"role": "assistant", "content": "hi"})
    record_id = session.append_message(
        {"role": "user", "content": compact_summary_message("what happened")}, source=COMPACT_SUMMARY_SOURCE,
    )

    items = project_timeline(session)

    marker = [item for item in items if item["kind"] == "compaction"]
    assert marker == [{"id": record_id, "kind": "compaction", "text": "what happened", "order": 2}]
    assert all(item.get("text") != compact_summary_message("what happened") for item in items)


def test_a_turn_compacted_after_it_ended_keeps_its_result_row(tmp_path):
    llm = ScriptLLM([_final("first answer"), "SUMMARY"])
    session = Session.create("outcome", tmp_path)
    agent = create_agent(llm, [], session)
    agent.run("FIRST-QUESTION")
    agent.compact()

    items = project_timeline(session)

    assert items[-1]["kind"] == "compaction"
    assert "turn_elapsed_ms" not in items[-1]
    reply = items[-2]
    assert reply["kind"] == "text" and reply["role"] == "assistant"


def _reads(count: int):
    return response(content="", calls=[
        {"id": f"r{index}", "name": "read", "arguments": {"file": f"{index}.txt", "max_chars": 1_000_000}} for index in range(count)
    ])


def test_large_files_read_together_all_reach_the_model(tmp_path):
    """They used to fill the window: a summary was written before the model had seen any of them."""
    for index in range(4):
        text = "".join(f"file {index} line {number}\n" for number in range(1, 6_000))
        (tmp_path / f"{index}.txt").write_text(text, encoding="utf-8")
    llm = ScriptLLM([_reads(4), _final("done")], context_limit=40_000)
    agent = create_agent(llm, [read_file_tool], Session.create("large", tmp_path))
    agent.run("read them")

    assert not any(_is_summary_request(messages) for messages in llm.seen_messages)
    results = [json.loads(message["content"]) for message in llm.seen_messages[1] if message.get("role") == "tool"]
    assert len(results) == 4
    for index, result in enumerate(results):
        assert f"1|file {index} line 1\n" in result["data"]["content"]
        assert result["data"]["truncated"] and result["data"]["next_start_line"] > 50
