"""Turn a conversation of another coding agent into a session of Wright's."""

from __future__ import annotations

import json
import re
from pathlib import Path
from uuid import uuid4

from ...domain.model.migration import ForeignCall, Said
from ...domain.model.session import COMPACT_SUMMARY_SOURCE, Session
from ...domain.model.session.conversation import compact_summary_message
from ...domain.model.session.imported import SESSION_IMPORTED_SOURCE, imported_message
from ...domain.model.tool import ToolCall, ToolResult

# Enough to go on from. What a tool said long ago is seldom needed, and a page has to carry it all.
# Calls before the last _KEPT_CALLS are left out; what was said stays.
_KEPT_CALLS, _RECENT_CALLS, _RECENT_CHARS, _OLD_CHARS = 200, 20, 8_000, 600
_NOT_IN_A_NAME = re.compile(r"[^A-Za-z0-9_-]+")


def _short(text: str, limit: int) -> str:
    return text if len(text) <= limit else f"{text[:limit]}\n[{len(text) - limit} more characters were not imported]"


def _shortened(value: object, limit: int) -> object:
    if isinstance(value, str):
        return _short(value, limit)
    if isinstance(value, dict):
        return {str(key): _shortened(item, limit) for key, item in value.items()}
    if isinstance(value, list):
        return [_shortened(item, limit) for item in value]
    return value


def imported_session(said: list[Said], *, cwd: Path, title: str, tool: str, session_id: str = "") -> Session:
    """Raises ValueError when nobody said anything."""
    session = Session.create(title, cwd, session_id=session_id or uuid4().hex[:12])
    calls = [call for message in said for call in message.calls]
    limits = {id(call): _OLD_CHARS for call in calls[-_KEPT_CALLS:]}
    limits.update({id(call): _RECENT_CHARS for call in calls[-_RECENT_CALLS:]})
    asked = False
    for message in said:
        if message.who == "summary":
            session.append_message(
                {"role": "user", "content": compact_summary_message(message.text)}, source=COMPACT_SUMMARY_SOURCE,
            )
        elif message.who == "user":
            _finish(session, message.at)
            session.begin_user_turn(message.text)
            _started(session, message.at)
            session.append_user_message(message.text)
            asked = True
        elif asked:
            _record(session, message, limits)
        if message.stopped and asked:
            _finish(session, message.at, stopped=True)
    if not asked:
        raise ValueError("the conversation has no message from a person")
    _finish(session, None)
    session.append_message({"role": "user", "content": imported_message(tool)}, source=SESSION_IMPORTED_SOURCE)
    return session


def _record(session: Session, message: Said, limits: dict[int, int]) -> None:
    calls: list[tuple[ToolCall, ForeignCall]] = []
    for call in message.calls:
        if id(call) not in limits:
            continue
        name = _NOT_IN_A_NAME.sub("_", call.name)[:64] or "tool"
        # A session holds each id once, and a conversation that was continued elsewhere may repeat them.
        calls.append((ToolCall(name, _shortened(call.arguments, limits[id(call)]), id=f"call_{uuid4().hex[:24]}"), call))  # type: ignore[arg-type]
    if not calls and not message.text.strip():
        return
    session.record_assistant_turn(
        message.text,
        {"content": message.text, "reasoning": "", "tool_calls": [], "final_answer": None if calls else message.text},
        "tool_calls" if calls else "final", [made for made, _ in calls],
    )
    run = session.active_run()
    if run is not None and message.at is not None:
        run.ended_at = max(run.started_at or 0, message.at)
    for made, call in calls:
        output = _short(call.output, limits[id(call)])
        if not call.answered:
            result = ToolResult.fail("no result was recorded")
        else:
            result = ToolResult.success(output) if call.ok else ToolResult.fail(output or "failed")
        session.record_tool_execution(made.id, result, started_at=call.started_at, ended_at=call.ended_at)
        session.append_message({
            "role": "tool", "tool_call_id": made.id, "content": json.dumps(result.to_model_dict(), ensure_ascii=False),
        })


def _started(session: Session, at: float | None) -> None:
    run = session.active_run()
    if run is not None:
        run.started_at = run.ended_at = at


def _finish(session: Session, at: float | None, *, stopped: bool = False) -> None:
    run = session.active_run()
    if run is None or run.status != "running":
        return
    ended = run.ended_at if at is None or not stopped else at
    run.finish("cancelled" if stopped else "completed")
    run.ended_at = ended
    if not stopped:
        session.committed_turn_ids.append(session.agent_root_turn_id)


__all__ = ["imported_session"]
