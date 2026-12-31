"""Requests read again from the log of a session, whether it runs or not."""

from __future__ import annotations

from typing import Any

from ...domain.gateway.request_log import RequestLog
from ...domain.model.llm.tool_changes import is_tool_change, tools_after
from ...domain.model.session import Session
from ...domain.model.session.request_places import PlacedReminder, ToolChange
from ...domain.model.tool_names import READ_RESULT
from ..workspace.context_usage import classify_context
from ..workspace.sent_request import SentRequest
from .context import ContextBuilder, ContextCompactor, view_from_request


def recorded_request(log: RequestLog | None, request_id: str) -> dict[str, Any] | None:
    """A logged request whole, laid out like ``ModelTurnRunner.request_context``, plus its reply."""
    stored = log.read(request_id) if log is not None else None
    if stored is None:
        return None
    view = view_from_request(stored)
    sent = _as_sent(stored)
    report = classify_context(
        view, watermark=stored.get("watermark"), limit=stored.get("context_limit"), detail=True, sent=sent,
    )
    meta = {key: stored.get(key) for key in ("id", "at", "model", "transport")}
    return {
        "report": report, "messages": list(view.messages), "tools": list(view.tools), "sent": sent,
        "meta": meta, "response": stored.get("response"),
    }


def saved_context(session: Session, log: RequestLog | None) -> dict[str, Any]:
    """The context a session was left with, laid out like ``ModelTurnRunner.request_context``.

    The last request it sent tells the system prompt, the tools and the reminders; the conversation is the saved
    one, so what came back is in it too. ``kept`` is false when that request is no longer in the log: then only
    the conversation is known.
    """
    stored = _last_request(session, log)
    before = session.request_context_breakdown
    system, reminders, changes = _around_the_conversation(stored or {})
    watermark = (stored or {}).get("watermark")
    limit = (stored or {}).get("context_limit") or before.get("limit")
    reserve = int(((stored or {}).get("numbers") or {}).get("output_reserve_tokens") or 0)
    compactor = ContextCompactor(watermark) if watermark is not None else ContextCompactor(float("inf"))
    tools = (stored or {}).get("tools") or ()
    view = ContextBuilder(compactor).build(
        session.message_records, tools=tools, reminders=reminders,
        tool_changes=changes, system_prompt=system,
        context_limit=limit, output_reserve_tokens=reserve, left_out=session.left_out_results,
        unseen=session.unseen_results, readable=READ_RESULT in tools_after(tools, [change.message for change in changes]),
    )
    sent = _as_sent(stored or {})
    report = classify_context(view, watermark=watermark, limit=limit, detail=True, sent=sent)
    return {
        "report": report, "messages": list(view.messages), "tools": list(view.tools), "kept": stored is not None,
        "sent": sent,
    }


def _as_sent(stored: dict[str, Any]) -> SentRequest:
    """How a stored request went out. The client's word when it sent it counts before the one from just before."""
    if "sent" in stored:
        return SentRequest((stored.get("response") or {}).get("sent") or stored["sent"])
    # From before this was kept.
    model = stored.get("model")
    return SentRequest({"transport": stored.get("transport"), "params": {"model": model} if model else {}})


def _last_request(session: Session, log: RequestLog | None) -> dict[str, Any] | None:
    if log is None:
        return None
    for turn in reversed(session.turns):
        request_id = turn.parsed.get("request_id") if isinstance(turn.parsed, dict) else None
        if request_id:
            return log.read(str(request_id))
    return None


def _around_the_conversation(stored: dict[str, Any]) -> tuple[str | None, list[PlacedReminder], list[ToolChange]]:
    """The system prompt of a stored request, its reminders and the changes of its tools after the messages they followed."""
    system: str | None = None
    reminders: list[PlacedReminder] = []
    changes: list[ToolChange] = []
    after = ""
    for entry in stored.get("entries") or ():
        message = entry.get("message") or {}
        content = message.get("content")
        if is_tool_change(message):
            changes.append(ToolChange(after, message))
        elif message.get("role") == "system":
            system = content if isinstance(content, str) and system is None else system
        elif entry.get("source") == "transient" and isinstance(content, str):
            reminders.append(PlacedReminder(after, content))
        after = str(entry.get("record_id") or after)
    return system, reminders, changes


__all__ = ["recorded_request", "saved_context"]
