"""What a conversation's requests said besides its messages, and where.

Providers cache a request by its beginning, so what was sent once keeps its place in every later
request, also after a restart. That is why the session keeps this.

A reminder is saved without its text: it can quote long-term memory, and what is forgotten there
must not stay behind in a session file. The text is known again when the reminder still holds.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PlacedReminder:
    """``text`` as a user message after the record ``after`` (empty: at the end)."""

    after: str
    text: str
    # A note about the plan as it was then. It is not withdrawn when the plan moves on.
    plan: bool = False
    # Read from a saved session: what ``text`` was, by its digest.
    digest: str = ""


@dataclass(frozen=True)
class ToolChange:
    """``message`` after the record ``after``. The rest is what holds from there on."""

    after: str
    message: dict[str, Any]
    guidance: frozenset[str] = frozenset()
    sections: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class ConversationTools:
    """The start of a conversation's requests, and the changes since."""

    key: tuple[str, ...]
    tools: tuple[dict[str, Any], ...]
    prompt: str | None
    changes: tuple[ToolChange, ...] = ()


def text_digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def with_text(notes: Sequence[PlacedReminder], standing: Sequence[str]) -> list[PlacedReminder]:
    """The reminders with their text; one that was saved and holds no more is left out."""
    texts = {text_digest(text): text for text in standing} if any(note.digest for note in notes) else {}
    return [
        PlacedReminder(note.after, texts[note.digest]) if note.digest else note
        for note in notes if not note.digest or note.digest in texts
    ]


def reminders_to_stored(notes: Sequence[PlacedReminder]) -> list[dict[str, Any]]:
    return [
        {"after": note.after, "plan": note.text} if note.plan
        else {"after": note.after, "digest": note.digest or text_digest(note.text)}
        for note in notes
    ]


def reminders_from_stored(value: Any) -> tuple[PlacedReminder, ...]:
    """Anything that is not as it was written is left out: the reminder is then placed anew."""
    notes = []
    for item in value if isinstance(value, list) else ():
        if not isinstance(item, dict) or not isinstance(item.get("after"), str):
            continue
        if isinstance(item.get("plan"), str):
            notes.append(PlacedReminder(item["after"], item["plan"], plan=True))
        elif isinstance(item.get("digest"), str) and item["digest"]:
            notes.append(PlacedReminder(item["after"], "", digest=item["digest"]))
    return tuple(notes)


def tools_to_stored(kept: Mapping[str, ConversationTools]) -> dict[str, Any]:
    return {
        way: {
            "key": list(state.key), "tools": list(state.tools), "prompt": state.prompt,
            "changes": [
                {
                    "after": change.after, "message": change.message, "guidance": sorted(change.guidance),
                    "sections": [list(section) for section in change.sections],
                }
                for change in state.changes
            ],
        }
        for way, state in kept.items()
    }


def tools_from_stored(value: Any) -> dict[str, ConversationTools]:
    """Without what cannot be read: that conversation then begins anew with the tools it has."""
    kept = {}
    for way, state in value.items() if isinstance(value, dict) else ():
        try:
            kept[str(way)] = _conversation_tools(state)
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    return kept


def _conversation_tools(state: dict[str, Any]) -> ConversationTools:
    prompt = state["prompt"]
    if prompt is not None and not isinstance(prompt, str):
        raise TypeError("prompt")
    return ConversationTools(
        tuple(str(part) for part in state["key"]), tuple(dict(tool) for tool in state["tools"]), prompt,
        tuple(
            ToolChange(
                str(change["after"]), dict(change["message"]), frozenset(change["guidance"]),
                tuple((str(name), str(text)) for name, text in change["sections"]),
            )
            for change in state["changes"]
        ),
    )


__all__ = [
    "ConversationTools", "PlacedReminder", "ToolChange", "reminders_from_stored", "reminders_to_stored",
    "text_digest", "tools_from_stored", "tools_to_stored", "with_text",
]
