"""What the user points at beside a message: text of the conversation or of the one beside it, or a part of a page.

A message keeps its quotes in a field of their own, next to what the user wrote:
where each one stands is for the interfaces, and quoted words are not the user's.
The model reads them as text, made when a request is put together.

A part of a page (``from`` is "page") is described in ``text`` by what the page
told. The user's own words about it are in ``note``. ``label`` names it in a few
words, ``url`` is the page's address, and ``image`` the id of the message's
picture that shows it.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from .block_marks import BLOCKS_KEY
from .side import is_side_session

QUOTE_SOURCES = ("main", "side", "page")
MAX_QUOTES = 50
MAX_QUOTE_CHARS = 10_000
# Of a part of a page, and how long each may be.
_PAGE_FIELDS = {"note": MAX_QUOTE_CHARS, "label": 200, "url": 2_000, "image": 200}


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
            raise ValueError("a quote must come from the main or the side conversation, or from a page")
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
        if item["from"] == "page":
            for name, limit in _PAGE_FIELDS.items():
                value = item.get(name)
                if value is None or value == "":
                    continue
                if not isinstance(value, str) or len(value) > limit:
                    raise ValueError(f"the {name} of a part of a page must be a text of at most {limit} characters")
                quote[name] = value
        cleaned.append(quote)
    return cleaned


def quoted_lines(text: str) -> str:
    return "\n".join(f"> {line}".rstrip() for line in text.split("\n"))


def shown_quote(quote: dict[str, Any]) -> str:
    """A quote as people read it: the text itself, or which part of a page and what was said about it."""
    if quote["from"] != "page":
        return str(quote["text"])
    label = str(quote.get("label") or quote["text"].split("\n", 1)[0])
    return f"{label}: {quote['note']}" if quote.get("note") else label


def said_on_pages(quotes: Sequence[dict[str, Any]]) -> str:
    """What the user wrote about parts of pages, with the pages' addresses and nothing a page says."""
    return "\n".join(
        f"About a part of the page {quote.get('url', '')}: {quote['note']}"
        for quote in quotes if quote["from"] == "page" and quote.get("note")
    )


def _for_model(quote: dict[str, Any], images: Sequence[str]) -> str:
    lines = quoted_lines(quote["text"])
    if quote["from"] != "page":
        return f"The user quotes this from the {quote['from']} conversation:\n{lines}"
    image = quote.get("image")
    picture = f", shown in attached picture {images.index(image) + 1}" if image in images else ""
    said = f"\nThe user says about it: {quote['note']}" if quote.get("note") else ""
    return f"The user points at this part of the page {quote.get('url', '')}{picture}:\n{lines}{said}"


def with_quotes(text: str, quotes: Sequence[dict[str, Any]], images: Sequence[str] = ()) -> str:
    """A message with its quotes, for the model. ``images`` are the ids of its pictures. A command stays first."""
    if not quotes:
        return text
    said = [_for_model(quote, images) for quote in quotes]
    return "\n\n".join(filter(None, [text, *said] if text.startswith("/") else [*said, text]))


def for_model(message: dict[str, Any]) -> dict[str, Any]:
    """A stored message as the model gets it: its quotes are part of the text. The original stays as it is."""
    if BLOCKS_KEY in message:
        message = {key: value for key, value in message.items() if key != BLOCKS_KEY}
    quotes = message.get("quotes")
    if not quotes:
        return message
    text = with_quotes(str(message.get("content") or ""), quotes, message.get("attachments") or ())
    others = [part for part in message.get("parts") or () if part.get("type") != "text"]
    rest = {key: value for key, value in message.items() if key != "quotes"}
    return {**rest, "content": text, "parts": [{"type": "text", "text": text}, *others]}


__all__ = [
    "MAX_QUOTES", "MAX_QUOTE_CHARS", "clean_quotes", "for_model", "quoted_lines", "said_on_pages", "shown_quote", "with_quotes",
]
