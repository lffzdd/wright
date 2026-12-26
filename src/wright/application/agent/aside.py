"""Answer a question about the conversation without adding to it.

The question goes out behind the same messages and tools as the turn in
progress, so the provider's cached prefix is reused. Nothing is recorded in the
transcript and no tool runs: the answer comes from what the conversation holds.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from ...domain.model.llm import ModelRequest
from ...domain.model.llm.events import ContentDelta, ContentDone, UsageEvent
from ...domain.model.llm.provider_usage import usage_from_provider

if TYPE_CHECKING:
    from .model_turn import ModelTurnRunner

_INSTRUCTIONS = """\
<side-question>
The user asks something on the side, in a small window next to this conversation. \
{state} Your answer is shown only in that window; it does not become part of this conversation, \
so do not continue the task and do not announce next steps.
You have no tools for this answer: a tool call would not run. Answer in words from what is in the \
conversation above. If that is not enough, say what is missing instead of guessing. \
Be brief, and use the language of the question.
</side-question>"""
_RUNNING = "The task goes on meanwhile and is not interrupted."
_IDLE = "No task is running at the moment."
_NO_TOOLS_AGAIN = "Your last reply called a tool, which did not run. Reply in words only."
_STILL_RUNNING = json.dumps({"ok": True, "err": "", "data": "[this call has not finished yet; there is no result so far]"})


class AsideError(RuntimeError):
    """The model gave no answer to a side question."""


def closed_calls(messages: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The messages with a stand-in result for every tool call that has none yet.

    Providers refuse a call without its result, which is how a conversation
    looks while its tools run.
    """
    closed: list[dict[str, Any]] = []
    waiting: list[str] = []

    def close() -> None:
        closed.extend({"role": "tool", "tool_call_id": call_id, "content": _STILL_RUNNING} for call_id in waiting)
        waiting.clear()

    for message in messages:
        if message.get("role") == "tool":
            if message.get("tool_call_id") in waiting:
                waiting.remove(message["tool_call_id"])
        else:
            close()
            waiting.extend(str(call.get("id") or "") for call in message.get("tool_calls") or ())
        closed.append(message)
    close()
    return closed


def aside_message(
    question: str, earlier: Sequence[tuple[str, str]], *, running: bool, reply_so_far: str = "",
) -> dict[str, Any]:
    """The question as the last message of the request, with the side conversation up to it."""
    parts = [_INSTRUCTIONS.format(state=_RUNNING if running else _IDLE)]
    if reply_so_far.strip():
        parts.append(f"What you have written so far in the reply in progress:\n{reply_so_far.strip()}")
    parts.extend(f"Asked on the side before:\n{asked}\n\nYour answer:\n{answer}" for asked, answer in earlier)
    parts.append(f"The question:\n{question}")
    return {"role": "user", "content": "\n\n".join(parts)}


def answer_aside(
    turn: ModelTurnRunner,
    question: str,
    earlier: Sequence[tuple[str, str]] = (),
    *,
    running: bool,
    on_piece: Callable[[str], None],
    is_cancelled: Callable[[], bool],
) -> str:
    """Ask the session's model; returns the whole answer, or what came before it was cancelled."""
    view, reply_so_far = turn.view_for_aside()
    messages = closed_calls(view.messages)
    asked = aside_message(question, earlier, running=running, reply_so_far=reply_so_far)
    for note in ("", _NO_TOOLS_AGAIN):
        last = {**asked, "content": f"{asked['content']}\n\n{note}"} if note else asked
        request = turn.model_request(
            [*messages, last], view,
            breakpoints=tuple(count for count in view.cache_breakpoints if count <= len(view.entries)),
        )
        answer = _read_answer(turn, request, on_piece, is_cancelled)
        if answer.strip() or is_cancelled():
            return answer.strip()
    raise AsideError("the model returned no answer")


def _read_answer(
    turn: ModelTurnRunner, request: ModelRequest, on_piece: Callable[[str], None], is_cancelled: Callable[[], bool],
) -> str:
    pieces: list[str] = []
    answer = ""
    stream = turn.llm(request, tools=list(request.tools))
    for event in stream:
        if isinstance(event, UsageEvent):
            turn.record_auxiliary_usage(usage_from_provider(event.usage, cost_usd=event.cost_usd))
        elif isinstance(event, ContentDone):
            answer = event.content or ""
        elif is_cancelled():
            close = getattr(stream, "close", None)
            if callable(close):
                close()
            break
        elif isinstance(event, ContentDelta):
            pieces.append(event.piece)
            on_piece(event.piece)
    return answer or "".join(pieces)


__all__ = ["AsideError", "answer_aside", "aside_message", "closed_calls"]
