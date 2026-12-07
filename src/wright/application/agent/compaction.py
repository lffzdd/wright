"""Summarize a conversation so later requests start from the summary.

The summary is stored as one record with ``COMPACT_SUMMARY_SOURCE``; the
records before it stay in the transcript and the timeline. Requests are built
from the system prompt and the latest summary onward (``since_last_summary``).

The history goes to the summarizer as plain text, not as native tool calls,
so any model and protocol can read it without the tools being defined.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import Any

from ...domain.gateway.llm_gateway import ILLMProvider
from ...domain.model.llm import UsageRecord
from ...domain.model.llm.events import ContentDone, UsageEvent
from ...domain.model.llm.provider_usage import usage_from_provider
from ...domain.model.session import (
    COMPACT_SUMMARY_SOURCE,
    Session,
    compact_summary_message,
)

# Per message and in total, so one huge tool result or a very long history
# cannot crowd out everything else. The newest text is kept when cutting.
_MESSAGE_CHARS = 4_000
_TRANSCRIPT_CHARS = 400_000

SUMMARY_SYSTEM = (
    "You compact a coding agent's conversation so the agent can continue the work from your summary "
    "alone. Everything before the summary will be dropped from its context."
)

SUMMARY_INSTRUCTIONS = """Write a summary of the conversation above for the agent to continue from. Cover:

1. The user's requests and intent, in their own words where it matters, including any that changed.
2. Decisions made and constraints given, and why.
3. Files read or changed, with the parts that matter (paths, function names, short code where needed).
4. Errors met and how they were fixed; anything tried that did not work.
5. Where the work stands: what is done, what is in progress, what comes next.

Be specific and complete; leave out pleasantries. Write in the language the user writes in.
Do not call tools. Reply with the summary only."""

class CompactionError(RuntimeError):
    """The summary could not be written; the conversation is left as it was."""


def render_transcript(messages: Sequence[dict[str, Any]]) -> str:
    """The conversation as plain text, oldest first, without the system prompt."""
    lines: list[str] = []
    for message in messages:
        role = str(message.get("role") or "")
        if role == "system":
            continue
        text = _clip(_text(message.get("content")))
        if role == "tool":
            lines.append(f"[tool result {message.get('tool_call_id', '')}]\n{text}")
            continue
        if text:
            lines.append(f"[{role}]\n{text}")
        for call in message.get("tool_calls") or ():
            function = (call.get("function") or {}) if isinstance(call, dict) else {}
            lines.append(f"[{role} calls {function.get('name', '?')}] {_clip(str(function.get('arguments') or ''))}")
    transcript = "\n\n".join(lines)
    if len(transcript) > _TRANSCRIPT_CHARS:
        transcript = "[… earlier messages cut …]\n\n" + transcript[-_TRANSCRIPT_CHARS:]
    return transcript


def summarize(
    llm: ILLMProvider,
    messages: Sequence[dict[str, Any]],
    *,
    instructions: str = "",
    record_usage: Callable[[UsageRecord], None] | None = None,
) -> str:
    """Ask the model for a summary of ``messages``; raises ``CompactionError`` when it gives none."""
    focus = f"\n\nThe user asked the summary to focus on: {instructions.strip()}" if instructions.strip() else ""
    request = [
        {"role": "system", "content": SUMMARY_SYSTEM},
        {"role": "user", "content": f"<conversation>\n{render_transcript(messages)}\n</conversation>\n\n"
                                    f"{SUMMARY_INSTRUCTIONS}{focus}"},
    ]
    content = ""
    finish = None
    try:
        for event in llm(request):
            if isinstance(event, ContentDone):
                content, finish = event.content, event.finish_reason
            elif isinstance(event, UsageEvent) and record_usage is not None:
                record_usage(usage_from_provider(event.usage, cost_usd=event.cost_usd))
    except Exception as exc:
        raise CompactionError(f"the summary request failed: {type(exc).__name__}: {exc}") from exc
    if not content.strip():
        raise CompactionError("the model returned an empty summary")
    if finish not in {None, "stop", "end_turn"}:
        raise CompactionError(f"the summary did not finish ({finish})")
    return content.strip()


def append_summary(session: Session, summary: str) -> str:
    """Store the summary as the point later requests start from; returns its record id."""
    message = {"role": "user", "content": compact_summary_message(summary)}
    return session.append_message(message, source=COMPACT_SUMMARY_SOURCE)


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(part.get("text") or "") for part in content if isinstance(part, dict))
    return json.dumps(content, ensure_ascii=False) if content is not None else ""


def _clip(text: str) -> str:
    if len(text) <= _MESSAGE_CHARS:
        return text
    half = _MESSAGE_CHARS // 2
    return f"{text[:half]}\n[… {len(text) - _MESSAGE_CHARS} characters cut …]\n{text[-half:]}"


__all__ = [
    "CompactionError",
    "append_summary",
    "render_transcript",
    "summarize",
]
