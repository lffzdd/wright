"""Text the user quoted from the conversation, or from the one beside it.

A message keeps its quotes in a field of their own, next to what the user wrote:
where each one stands is for the interfaces, and quoted words are not the user's.
The model reads them as text, made when a request is put together.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from .side import is_side_session

QUOTE_SOURCES = ("main", "side")
MAX_QUOTES = 50
MAX_QUOTE_CHARS = 10_000


def clean_quotes(value: Any) -> list[dict[str, Any]]:
    """Quotes as they are stored, from what an interface sent. Raises ``ValueError`` for anything else.

    ``at`` is the message, reasoning or tool call a quote was taken from, and
    ``nth`` which time its text occurs there. ``side`` is the id of the side
    conversation it stands in, as there can be several.
    """
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_QUOTES:
        raise ValueError(f"quotes must be a list of at most {MAX_QUOTES}")
    cleaned: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict) or item.get("from") not in QUOTE_SOURCES:
            raise ValueError("a quote must come from the main or the side conversation")
        text, at, nth = item.get("text"), item.get("at"), item.get("nth")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_QUOTE_CHARS:
            raise ValueError(f"a quote needs a text of at most {MAX_QUOTE_CHARS} characters")
        quote: dict[str, Any] = {"from": item["from"], "text": text}
        if at is not None:
            if not isinstance(at, str) or not at or len(at) > 200:
                raise ValueError("the place of a quote must be an id")
            quote["at"] = at
        side = item.get("side")
        if side is not None:
            if not isinstance(side, str) or not is_side_session(side) or len(side) > 200:
                raise ValueError("the side conversation of a quote must be an id")
            quote["side"] = side
        if nth is not None:
            if not isinstance(nth, int) or isinstance(nth, bool) or nth < 1:
                raise ValueError("a quote occurs for the first time or a later one")
            quote["nth"] = nth
        cleaned.append(quote)
    return cleaned


def quoted_lines(text: str) -> str:
    return "\n".join(f"> {line}".rstrip() for line in text.split("\n"))


def with_quotes(text: str, quotes: Sequence[dict[str, Any]]) -> str:
    """A message with its quotes, for the model. A command stays first."""
    if not quotes:
        return text
    said = [f"The user quotes this from the {quote['from']} conversation:\n{quoted_lines(quote['text'])}" for quote in quotes]
    return "\n\n".join(filter(None, [text, *said] if text.startswith("/") else [*said, text]))


def for_model(message: dict[str, Any]) -> dict[str, Any]:
    """A stored message as the model gets it: its quotes are part of the text. The original stays as it is."""
    quotes = message.get("quotes")
    if not quotes:
        return message
    text = with_quotes(str(message.get("content") or ""), quotes)
    others = [part for part in message.get("parts") or () if part.get("type") != "text"]
    rest = {key: value for key, value in message.items() if key != "quotes"}
    return {**rest, "content": text, "parts": [{"type": "text", "text": text}, *others]}


__all__ = ["MAX_QUOTES", "MAX_QUOTE_CHARS", "clean_quotes", "for_model", "quoted_lines", "with_quotes"]
