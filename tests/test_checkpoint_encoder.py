"""The incremental checkpoint writer: the same document, without encoding the history again."""
import json
from collections import Counter

import pytest

from wright.domain.model.llm.usage import UsageRecord
from wright.domain.model.session import MessageRecord, Session
from wright.domain.model.tool import ToolCall, ToolResult
from wright.domain.protocol import build_tool_results_messages
from wright.infrastructure.persistence.session import encoder as encoder_module
from wright.infrastructure.persistence.session import repository
from wright.infrastructure.persistence.session.codec import _serialize_session
from wright.infrastructure.persistence.session.encoder import CheckpointEncoder
from wright.infrastructure.persistence.session.repository import FileSessionRepository


def _add_turn(session, number, *, finish=True):
    session.begin_user_turn(f"ask {number}")
    session.append_message({"role": "user", "content": f"ask {number} 你好"})
    call = ToolCall("read", {"file": f"{number}.txt"}, f"call_{number}")
    turn = session.record_assistant_turn(
        assistant_raw="", parsed={"tool_calls": [{"name": "read", "arguments": call.arguments}]},
        route="tool_calls", tool_calls=[call],
    )
    if finish:
        result = ToolResult.success({"content": "x"})
        session.record_tool_execution(call.id, result, started_at=1.0, ended_at=2.0)
        session.append_message(build_tool_results_messages([(call, result)])[0])
    return turn


@pytest.fixture
def session(tmp_path):
    created = Session.create("goal", tmp_path)
    for number in range(5):
        _add_turn(created, number)
    return created


def _same_document(encoder, session):
    saved = json.loads(encoder.encode(session))
    whole = json.loads(json.dumps(_serialize_session(session), ensure_ascii=False))
    saved.pop("saved_at"), whole.pop("saved_at")
    assert saved == whole
    return saved["session"]


@pytest.fixture
def encoded(monkeypatch):
    counts = Counter()
    for name in ("_serialize_message", "_serialize_turn", "_serialize_execution"):
        original = getattr(encoder_module, name)

        def counting(record, *, _name=name, _original=original):
            counts[_name] += 1
            return _original(record)
        monkeypatch.setattr(encoder_module, name, counting)
    return counts


def test_a_save_encodes_only_what_is_new(session, encoded):
    encoder = CheckpointEncoder()
    encoder.encode(session)
    assert encoded["_serialize_turn"] == encoded["_serialize_execution"] == 5
    encoded.clear()

    encoder.encode(session)
    assert not encoded

    before = len(session.message_records)
    _add_turn(session, 5)
    _same_document(encoder, session)
    assert encoded == {
        "_serialize_message": len(session.message_records) - before, "_serialize_turn": 1, "_serialize_execution": 1,
    }


def test_changes_to_saved_records_reach_the_file(session):
    encoder = CheckpointEncoder()
    pending = _add_turn(session, 5, finish=False)
    _same_document(encoder, session)

    session.tool_executions["call_5"].status = "running"
    assert _same_document(encoder, session)["tool_executions"]["call_5"]["status"] == "running"
    session.record_tool_execution("call_5", ToolResult.fail("no"), started_at=1.0, ended_at=2.0)
    assert _same_document(encoder, session)["tool_executions"]["call_5"]["result"]["err"] == "no"

    session.record_usage_for_turn(pending, UsageRecord(10, 4, 14))
    assert _same_document(encoder, session)["turns"][-1]["usage"]["total_tokens"] == 14
    pending.usage.cost_usd = 0.5
    assert _same_document(encoder, session)["turns"][-1]["usage"]["cost_usd"] == 0.5
    final = session.record_assistant_turn("done", {"final_answer": "done"}, "final")
    encoder.encode(session)
    session.record_verification(final, False, [])
    assert _same_document(encoder, session)["turns"][-1]["verification"]["approved"] is False
    session.tool_executions["call_1"].result.summary = "later"
    _same_document(encoder, session)


def test_records_replaced_or_cut_from_the_history_are_not_written_again(session):
    encoder = CheckpointEncoder()
    encoder.encode(session)
    first = session.message_records[0]
    session.message_records[0] = MessageRecord(first.id, {"role": "user", "content": "other"}, first.source)
    del session.message_records[-2:], session.turns[-1]
    del session.tool_executions["call_4"]
    assert _same_document(encoder, session)["message_records"][0]["message"]["content"] == "other"
    assert len(encoder._executions._entries) == len(session.tool_executions)


def test_empty_session_and_repeated_saves_stay_readable(tmp_path):
    session = Session.create("goal", tmp_path)
    store = FileSessionRepository(tmp_path / "checkpoints")
    store.save(session)
    assert store.load(session.session_id).message_records == session.message_records
    for number in range(3):
        _add_turn(session, number)
        path = store.save(session)
    assert store.load(session.session_id).wire_messages() == session.wire_messages()
    # Files written with indentation, by an earlier version, read the same.
    path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")), indent=2), encoding="utf-8")
    assert store.load(session.session_id).wire_messages() == session.wire_messages()


def test_a_failed_write_keeps_the_previous_file_and_the_next_save_is_complete(session, tmp_path, monkeypatch):
    store = FileSessionRepository(tmp_path / "checkpoints")
    path = store.save(session)
    before = path.read_bytes()
    _add_turn(session, 5)
    with monkeypatch.context() as patch:
        def fail(*_args, **_kwargs):
            raise OSError("disk full")
        patch.setattr(repository, "atomic_write", fail)
        with pytest.raises(OSError):
            store.save(session)
    assert path.read_bytes() == before
    store.save(session)
    assert store.load(session.session_id).wire_messages() == session.wire_messages()


def test_the_store_forgets_sessions_that_are_gone(tmp_path):
    store = FileSessionRepository(tmp_path / "checkpoints")
    for _ in range(3):
        store.save(Session.create("goal", tmp_path))
    kept = Session.create("goal", tmp_path)
    store.save(kept)
    assert len(store._encoders) == 1
