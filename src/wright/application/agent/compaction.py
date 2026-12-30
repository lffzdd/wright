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
from dataclasses import dataclass
from typing import Any

from ...domain.gateway.llm_gateway import ILLMProvider
from ...domain.model.llm import UsageRecord
from ...domain.model.llm.events import ContentDone, UsageEvent
from ...domain.model.llm.model_errors import is_context_full
from ...domain.model.llm.provider_usage import usage_from_provider
from ...domain.model.session import (
    COMPACT_SUMMARY_HEADER,
    COMPACT_SUMMARY_SOURCE,
    Session,
    compact_summary_message,
    compact_summary_text,
)
from ...utils.token_counter import estimate_tokens
from .compact_carry import carried_over

# Per message, so one huge tool result cannot crowd out everything else. A history that
# is still too long is rendered again with the next, shorter cut.
_MESSAGE_CHARS = (4_000, 1_000, 300)
# What people wrote, and an earlier summary, which stands for everything before it.
_USER_CHARS = 20_000
_TRANSCRIPT_CHARS = 400_000
# Share of the summarizer's window for the history; its instructions and the summary need the rest.
_HISTORY_SHARE = 0.7
# How often a history the summarizer refuses as too long is halved.
_SHORTER_ATTEMPTS = 3

SUMMARY_SYSTEM = (
    "You compact a coding agent's conversation so the agent can continue the work from your summary "
    "alone. Everything before the summary will be dropped from its context."
)

SUMMARY_INSTRUCTIONS = """Write a summary of the conversation above for the agent to continue from. Cover:

1. The user's requests and intent, in their own words where it matters, including any that changed.
2. Decisions made and constraints given, and why.
3. Files read or changed, with the parts that matter (paths, function names, short code where needed).
4. Errors met and how they were fixed.
5. Dead ends: every approach, library or idea that was tried or considered and dropped, by name, each
   with the reason. List them even when the work has moved on; the agent would otherwise try them again.
6. Where the work stands: what is done, what is in progress, what comes next.

If the conversation starts with an earlier summary, carry over what is still true from every section of it.
Be specific and complete; leave out pleasantries. Write in the language the user writes in.
Do not call tools. Reply with the summary only."""

class CompactionError(RuntimeError):
    """The summary could not be written; the conversation is left as it was."""


@dataclass
class CompactionBrake:
    """Stops automatic summaries that do not help, for the rest of the run.

    Each one costs a long request. A summarizer that is down would be asked before
    every step, and a conversation that is full again at once would never get on.
    """

    max_failures: int = 2
    max_refills: int = 3
    _run: str = ""
    _failures: int = 0
    _refills: int = 0
    _requests: int | None = None  # sent since the last summary of this run

    def enter(self, run_id: str) -> None:
        if run_id != self._run:
            self._run, self._failures, self._refills, self._requests = run_id, 0, 0, None

    @property
    def on(self) -> bool:
        return self._failures >= self.max_failures or self._refills >= self.max_refills

    def failed(self) -> None:
        self._failures += 1

    def summarized(self) -> None:
        soon = self._requests is not None and self._requests <= 2
        self._refills = self._refills + 1 if soon else 0
        self._failures, self._requests = 0, 0

    def sent(self) -> None:
        if self._requests is not None:
            self._requests += 1


def render_transcript(messages: Sequence[dict[str, Any]], max_chars: int = _TRANSCRIPT_CHARS) -> str:
    """The conversation as plain text, oldest first, without the system prompt.

    When it is too long, tool results and replies are cut shorter first. Then the
    middle goes: the start holds the task or an earlier summary, the end the current work.
    """
    transcript = ""
    for message_chars in _MESSAGE_CHARS:
        transcript = _render(messages, message_chars)
        if len(transcript) <= max_chars:
            return transcript
    mark = "\n\n[… messages in between cut …]\n\n"
    room = max(0, max_chars - len(mark))
    head = room // 4
    return transcript[:head] + mark + transcript[len(transcript) - (room - head):]


def _render(messages: Sequence[dict[str, Any]], message_chars: int) -> str:
    lines: list[str] = []
    for message in messages:
        role = str(message.get("role") or "")
        if role == "system":
            continue
        content = _text(message.get("content"))
        if content.startswith(COMPACT_SUMMARY_HEADER):
            # What was carried over next to it is carried over again, from the source.
            content = f"{COMPACT_SUMMARY_HEADER}\n{compact_summary_text(content)}"
        text = _clip(content, max(message_chars, _USER_CHARS) if role == "user" else message_chars)
        if role == "tool":
            lines.append(f"[tool result {message.get('tool_call_id', '')}]\n{text}")
            continue
        if text:
            lines.append(f"[{role}]\n{text}")
        for call in message.get("tool_calls") or ():
            function = (call.get("function") or {}) if isinstance(call, dict) else {}
            arguments = _clip(str(function.get("arguments") or ""), message_chars)
            lines.append(f"[{role} calls {function.get('name', '?')}] {arguments}")
    return "\n\n".join(lines)


def _transcript_for(llm: ILLMProvider, messages: Sequence[dict[str, Any]]) -> str:
    """The history cut to what the summarizer can read, as far as its window is known."""
    limit = getattr(llm, "context_limit", None)
    transcript = render_transcript(messages)
    if not limit:
        return transcript
    room = int(limit * _HISTORY_SHARE)
    # Characters per token differ between languages, so measure again after each cut.
    while (tokens := estimate_tokens(transcript)) > room and len(transcript) > 1_000:
        transcript = render_transcript(messages, int(len(transcript) * min(0.9, room / tokens)))
    return transcript


def summarize(
    llm: ILLMProvider,
    messages: Sequence[dict[str, Any]],
    *,
    instructions: str = "",
    record_usage: Callable[[UsageRecord], None] | None = None,
    is_cancelled: Callable[[], bool] = lambda: False,
) -> str:
    """Ask the model for a summary of ``messages``; raises ``CompactionError`` when it gives none."""
    transcript = _transcript_for(llm, messages)
    for _ in range(_SHORTER_ATTEMPTS):
        try:
            return _ask_for_summary(llm, transcript, instructions, record_usage, is_cancelled)
        except CompactionError as exc:
            if exc.__cause__ is None or not is_context_full(exc.__cause__):
                raise
            transcript = render_transcript(messages, len(transcript) // 2)
    return _ask_for_summary(llm, transcript, instructions, record_usage, is_cancelled)


def _ask_for_summary(
    llm: ILLMProvider,
    transcript: str,
    instructions: str,
    record_usage: Callable[[UsageRecord], None] | None,
    is_cancelled: Callable[[], bool],
) -> str:
    focus = f"\n\nThe user asked the summary to focus on: {instructions.strip()}" if instructions.strip() else ""
    request = [
        {"role": "system", "content": SUMMARY_SYSTEM},
        {"role": "user", "content": f"<conversation>\n{transcript}\n</conversation>\n\n"
                                    f"{SUMMARY_INSTRUCTIONS}{focus}"},
    ]
    content = ""
    finish = None
    try:
        stream = llm(request)
        for event in stream:
            if is_cancelled() and not isinstance(event, (ContentDone, UsageEvent)):
                close = getattr(stream, "close", None)
                if callable(close):
                    close()
                raise CompactionError("stopped")
            if isinstance(event, ContentDone):
                content, finish = event.content, event.finish_reason
            elif isinstance(event, UsageEvent) and record_usage is not None:
                record_usage(usage_from_provider(event.usage, cost_usd=event.cost_usd))
    except CompactionError:
        raise
    except Exception as exc:
        raise CompactionError(f"the summary request failed: {type(exc).__name__}: {exc}") from exc
    if not content.strip():
        raise CompactionError("the model returned an empty summary")
    if finish not in {None, "stop", "end_turn"}:
        raise CompactionError(f"the summary did not finish ({finish})")
    return content.strip()


def append_summary(
    session: Session, summary: str, context_limit: int | None = None, *, reads_results: bool = False,
) -> str:
    """Store the summary as the point later requests start from; returns its record id."""
    before = carried_over(session, context_limit, reads_results=reads_results)
    message = {"role": "user", "content": compact_summary_message(summary, before)}
    return session.append_message(message, source=COMPACT_SUMMARY_SOURCE)


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(part.get("text") or "") for part in content if isinstance(part, dict))
    return json.dumps(content, ensure_ascii=False) if content is not None else ""


def _clip(text: str, most: int) -> str:
    if len(text) <= most:
        return text
    half = most // 2
    return f"{text[:half]}\n[… {len(text) - most} characters cut …]\n{text[-half:]}"


__all__ = [
    "CompactionBrake",
    "CompactionError",
    "append_summary",
    "render_transcript",
    "summarize",
]
