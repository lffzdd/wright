"""Line breaks for Chinese and Japanese text in the terminal.

Rich and Textual break lines only at blanks, so a sentence without any counts as one word
and moves to the next line whole, which leaves a short line before it. Here every character
of such text can end a line, except where punctuation belongs to its neighbour.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from types import ModuleType

# Kana, bopomofo and ideographs. Korean puts blanks between words and wraps like English.
_WIDE = "\u3005-\u3007\u3040-\u312f\u31f0-\u31ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0003ffff"
_OPENING = "（［｛〔〈《「『【〖“"
_CLOSING = "、。，．：；？！）］｝〕〉》」』】〗”…—～·％"
_WORD = (
    # One character, or a run of anything else such as an English word or a path.
    rf"[{_OPENING}]*(?:[{_WIDE}][,.:;?!)\]}}’'\"]*|[^\s{_WIDE}{_OPENING}{_CLOSING}]+)[{_CLOSING}]*"
    rf"|[{_OPENING}{_CLOSING}]+"
)
_has_wide = re.compile(f"[{_WIDE}]").search

Words = Callable[[str], Iterator[tuple[int, int, str]]]


def _splitter(pattern: str, original: Words) -> Words:
    word = re.compile(pattern)

    def words(text: str) -> Iterator[tuple[int, int, str]]:
        if not _has_wide(text):
            yield from original(text)
            return
        for match in word.finditer(text):
            yield match.start(), match.end(), match.group()

    words.breaks_wide_text = True  # type: ignore[attr-defined]
    return words


def _replace(module: ModuleType, name: str, pattern: str) -> None:
    original = getattr(module, name, None)
    # Neither library offers a setting for this. A version without the function wraps as it ships.
    if original is not None and not hasattr(original, "breaks_wide_text"):
        setattr(module, name, _splitter(pattern, original))


def wrap_rich_text() -> None:
    """For everything Rich lays out, and Textual's own text, which uses the same function."""
    import rich._wrap

    _replace(rich._wrap, "words", rf"\s*(?:{_WORD})\s*")


def wrap_textual_input() -> None:
    """For the text a person types in Textual."""
    import textual._wrap

    _replace(textual._wrap, "chunks", rf"(?:{_WORD})\s*|\s+")


__all__ = ["wrap_rich_text", "wrap_textual_input"]
