"""Going on hours later leaves old tool results out, once, and loses nothing that was said."""

from __future__ import annotations

import json

import pytest

from tests.test_compaction import ScriptLLM, _final
from wright.application.agent import ContextBuilder, ContextCompactor
from wright.application.agent.long_pause import LONG_PAUSE_SECONDS, results_to_leave_out
from wright.application.composition.agent_factory import create_agent
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolResult
from wright.infrastructure.persistence.session import FileSessionRepository

BIG = "row of a large file\n" * 1_500


def _call(session: Session, call_id: str, data, *, name: str = "read", arguments: str | dict = "{}", **retention) -> str:
    session.append_message({"role": "assistant", "content": "", "tool_calls": [
        {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}]})
    result = ToolResult.success(data, **retention)
    return session.append_message(
        {"role": "tool", "tool_call_id": call_id, "content": json.dumps(result.to_dict())})


def _worked(tmp_path, count: int = 12) -> Session:
    session = Session.create("pause", tmp_path)
    session.append_user_message("Never touch legacy/billing.")
    _call(session, "skill", "SKILL-TEXT " * 2_000, retention="instruction", retention_key="skill:x")
    _call(session, "asked", {"question": "Which port?", "answer": "THE-USER-SAID-8123 " + "because " * 600}, name="ask_user")
    _call(session, "asked2", {"question": "Which host?", "answer": "THE-USER-SAID-BETA " + "because " * 600},
          name="call_tool", arguments='{"name": "ask_user", "arguments": {"question": "Which host?"}}')
    _call(session, "asked3", {"question": "Who?", "answer": "THE-USER-SAID-GAMMA " + "because " * 600},
          name="call_tool", arguments={"name": "ask_user", "arguments": {}})
    _call(session, "asked4", {"question": "When?", "answer": "THE-USER-SAID-DELTA " + "because " * 600},
          name="call_tool", arguments='{"name": "ask\\u005fuser", "arguments": {}}')
    _call(session, "short", "212 passed")
    for number in range(count):
        _call(session, f"big{number}", f"FILE-{number}\n{BIG}")
    session.append_message({"role": "assistant", "content": "All of it is read."})
    return session


def _went_on(session: Session, *, hours: float, replies: int = 1, **options):
    session.talked_at -= hours * 3600
    llm = ScriptLLM([_final("ok") for _ in range(replies)], context_limit=400_000)
    return llm, create_agent(llm, [], session, **{"summary_at": 0.9, **options})


def _sent(llm, index: int = -1) -> str:
    return json.dumps(llm.seen_messages[index], ensure_ascii=False)


def test_after_a_long_pause_old_results_are_left_out_and_words_stay(tmp_path):
    session = _worked(tmp_path)
    llm, agent = _went_on(session, hours=5)
    agent.run("go on")

    sent = _sent(llm)
    for kept in ("Never touch legacy/billing.", "SKILL-TEXT", "THE-USER-SAID-8123", "THE-USER-SAID-BETA", "THE-USER-SAID-GAMMA",
                 "THE-USER-SAID-DELTA", "212 passed", "All of it is read.",
                 "FILE-11", "FILE-10", "FILE-9"):
        assert kept in sent
    assert "FILE-0\\" not in sent and "FILE-5\\" not in sent
    # The records keep all of it.
    assert all(any(f"FILE-{n}\\n" in str(r.message.get("content")) for r in session.message_records) for n in range(12))


@pytest.mark.parametrize(("hours", "count", "options"), [
    (LONG_PAUSE_SECONDS / 3600 - 0.5, 12, {}),  # the cache is probably still there
    (5, 4, {}),  # too little to gain
    (5, 12, {"summary_at": None}),  # automatic compaction is off
])
def test_otherwise_nothing_changes(tmp_path, hours, count, options):
    session = _worked(tmp_path, count)
    llm, agent = _went_on(session, hours=hours, **options)
    agent.run("go on")
    assert session.left_out_results == []
    assert "FILE-0\\" in _sent(llm)


def test_the_same_results_stay_out_afterwards_and_after_a_restart(tmp_path):
    session = _worked(tmp_path)
    llm, agent = _went_on(session, hours=5, replies=2)
    agent.run("go on")
    agent.run("and on")
    first, second = llm.seen_messages
    old = [m for m in first if m["role"] == "tool"]
    assert [m for m in second if m["role"] == "tool"] == old

    checkpoints = FileSessionRepository(tmp_path / "checkpoints")
    checkpoints.save(session)
    again = checkpoints.load(session.session_id)
    assert again.left_out_results == session.left_out_results != []
    llm, agent = _went_on(again, hours=0)
    agent.run("still on")
    assert [m for m in llm.seen_messages[0] if m["role"] == "tool"] == old


def test_going_back_forgets_what_was_dropped(tmp_path):
    session = _worked(tmp_path)
    session.append_user_message("second")
    late = _call(session, "late", BIG)
    early = next(r.id for r in session.message_records if "FILE-0" in str(r.message.get("content")))
    session.left_out_results = [early, late]
    end = next(i for i, r in enumerate(session.message_records) if r.message.get("content") == "second")
    session.truncate_history(end)
    assert session.left_out_results == [early]


def test_an_older_copy_of_an_instruction_is_there_again_after_going_back(tmp_path):
    session = _worked(tmp_path)
    old = next(r.id for r in session.message_records if "SKILL-TEXT" in str(r.message.get("content")))
    _call(session, "again", "NEWER-TEXT " * 2_000, retention="instruction", retention_key="skill:x")
    session.append_message({"role": "assistant", "content": "Loaded again."})
    ids, saved = results_to_leave_out(session, ContextCompactor())
    assert saved and old not in ids


def _folding(session, compactor, left_out=()):
    return ContextBuilder(compactor).build(
        session.message_records, tools=[], context_limit=56_000, output_reserve_tokens=0,
        conversation_key=session.session_id, left_out=left_out)


def test_what_is_folded_already_does_not_come_back(tmp_path):
    session = _worked(tmp_path)
    compactor = ContextCompactor()
    before = _folding(session, compactor)
    assert before.folded_record_ids
    for number in range(8):
        _call(session, f"more{number}", BIG)
    session.append_message({"role": "assistant", "content": "Read."})
    ids, _ = results_to_leave_out(session, compactor)
    assert set(before.folded_record_ids) <= set(ids)
    otherwise = _folding(session, compactor.detached()).estimated_tokens
    assert _folding(session, compactor, ids).estimated_tokens <= otherwise


def test_a_result_the_model_never_saw_is_not_called_seen(tmp_path):
    session = Session.create("unseen", tmp_path)
    session.append_user_message("Read all of it.")
    ids = [_call(session, f"c{number}", BIG) for number in range(6)]
    # All six came with one reply.
    session.message_records = [r for r in session.message_records if not r.message.get("tool_calls")]
    session.message_records.insert(1, type(session.message_records[0])("reply", {"role": "assistant", "content": "calling"}))
    compactor = ContextCompactor(keep_recent_tool_results=0)
    unseen = ContextBuilder(compactor).build(
        session.message_records, tools=[], context_limit=22_000, output_reserve_tokens=0,
        conversation_key=session.session_id).folded_record_ids
    assert unseen and set(unseen) < set(ids)
    session.append_message({"role": "assistant", "content": "Read."})
    session.unseen_results = compactor.unseen()
    # Also by a program that was started again.
    sessions = FileSessionRepository(tmp_path / "sessions")
    sessions.save(session)
    again = sessions.load(session.session_id)
    for opened, folding in ((session, compactor), (again, ContextCompactor(keep_recent_tool_results=0))):
        left, _ = results_to_leave_out(opened, folding)
        assert not set(unseen) & set(left)
    view = ContextBuilder(ContextCompactor(keep_recent_tool_results=0)).build(
        again.message_records, tools=[], context_limit=22_000, output_reserve_tokens=0,
        conversation_key=again.session_id, unseen=again.unseen_results)
    told = {entry.record_id for entry in view.entries if "have not seen" in str(entry.message.get("content"))}
    assert set(unseen) <= told


def test_what_another_conversation_folded_is_not_taken_for_this_one(tmp_path):
    session = _worked(tmp_path)
    compactor = ContextCompactor()
    folded = _folding(session, compactor).folded_record_ids
    other = _worked(tmp_path)
    assert [r.id for r in other.message_records] == [r.id for r in session.message_records]
    assert results_to_leave_out(other, compactor) == results_to_leave_out(other, ContextCompactor())
    assert folded
