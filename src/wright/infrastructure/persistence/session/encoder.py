"""Write a session's checkpoint without encoding its whole history again.

A checkpoint is saved several times per model step and holds every message and
tool result so far. Nearly all of them are the same as last time, so their
encoded form is kept and joined. The file is one complete JSON document, the
same one ``codec`` describes.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from typing import Any

from ....domain.model.session import (
    MessageRecord,
    Session,
    ToolExecutionRecord,
    TurnRecord,
)
from .codec import (
    _serialize_execution,
    _serialize_frame,
    _serialize_message,
    _serialize_turn,
)

# Before it stands only when the checkpoint was saved, and by which version of the format.
CONTENT_STARTS = b', "session": '


def dump_checkpoint(payload: Any) -> bytes:
    # No indentation: it switches Python to its slow encoder.
    return json.dumps(payload, ensure_ascii=False).encode()


class _RecordCache:
    """Encoded records, each valid while the values it was built from are the same objects.

    Values are compared by identity: a replaced one is always seen, and at worst
    an unchanged record is encoded again. Records of finished steps are not
    edited in place.
    """

    def __init__(self, parts: Callable[[Any], tuple[Any, ...] | None], serialize: Callable[[Any], dict[str, Any]]):
        self._parts = parts
        self._serialize = serialize
        # Holding the record keeps its id() from being reused by another one.
        self._entries: dict[int, tuple[Any, tuple[Any, ...], bytes]] = {}

    def encode(self, records: Iterable[Any]) -> list[bytes]:
        entries: dict[int, tuple[Any, tuple[Any, ...], bytes]] = {}
        encoded: list[bytes] = []
        for record in records:
            parts = self._parts(record)
            known = self._entries.get(id(record))
            if parts is not None and known is not None and _same(known[1], parts):
                entries[id(record)] = known
                encoded.append(known[2])
                continue
            data = dump_checkpoint(self._serialize(record))
            if parts is not None:
                entries[id(record)] = (record, parts, data)
            encoded.append(data)
        # Records cut from the history are forgotten here.
        self._entries = entries
        return encoded


def _same(known: tuple[Any, ...], parts: tuple[Any, ...]) -> bool:
    return len(known) == len(parts) and all(a is b for a, b in zip(known, parts, strict=True))


def _message_parts(record: MessageRecord) -> tuple[Any, ...]:
    return record.id, record.message, record.source


def _turn_parts(turn: TurnRecord) -> tuple[Any, ...]:
    usage = tuple(vars(turn.usage).values()) if turn.usage is not None else ()
    verification = (turn.verification.approved, turn.verification.issues) if turn.verification is not None else ()
    # The lengths keep values from one group from standing in for another's.
    return (
        turn.step, turn.message_id, turn.parsed, turn.route, turn.error, turn.run_id, turn.step_id,
        len(turn.tool_execution_ids), *turn.tool_execution_ids, len(usage), *usage, len(verification), *verification,
    )


def _execution_parts(execution: ToolExecutionRecord) -> tuple[Any, ...] | None:
    """None while the call is unfinished: it is encoded anew each time."""
    if execution.result is None or execution.status in {"pending", "running"}:
        return None
    return (
        execution.call.id, execution.call.name, execution.call.arguments, *vars(execution.result).values(),
        execution.step, execution.status, execution.started_at, execution.ended_at,
        execution.run_id, execution.step_id,
    )


class CheckpointEncoder:
    """Encodes one session; keep the instance for as long as the session is being saved."""

    def __init__(self) -> None:
        self._messages = _RecordCache(_message_parts, _serialize_message)
        self._turns = _RecordCache(_turn_parts, _serialize_turn)
        self._executions = _RecordCache(_execution_parts, _serialize_execution)

    def encode(self, session: Session) -> bytes:
        frame = _serialize_frame(session)
        body = dump_checkpoint(frame.pop("session"))
        messages = self._messages.encode(list(session.message_records))
        turns = self._turns.encode(list(session.turns))
        executions = dict(session.tool_executions)
        calls = [
            dump_checkpoint(call_id) + b": " + data
            for call_id, data in zip(executions, self._executions.encode(executions.values()), strict=True)
        ]
        return b"".join((
            dump_checkpoint(frame)[:-1], CONTENT_STARTS, body[:-1],
            b', "message_records": [', b", ".join(messages),
            b'], "turns": [', b", ".join(turns),
            b'], "tool_executions": {', b", ".join(calls), b"}}}",
        ))
