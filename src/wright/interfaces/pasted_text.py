"""Long texts pasted into a terminal's input line.

The line holds a marker such as ``[Pasted text #1 +45 lines]``, so that what the
person types around it stays in view. The text takes its place when the message
is sent, opened in an editor or kept in the history.
"""

from __future__ import annotations

import re

_LONGEST_SHOWN = 1000
_MOST_LINES_SHOWN = 10
_MARKER = re.compile(r"\[Pasted text #\d+ (?:\+\d+ lines|\d+ characters)\]")
_LAST_MARKER = re.compile(rf"(?:{_MARKER.pattern}|\[Image #\d+\])$")


class PastedTexts:
    def __init__(self) -> None:
        self._texts: dict[str, str] = {}

    def fold(self, text: str) -> str:
        """What the line shows for a pasted text: a marker when it is long."""
        lines = len(text.splitlines())
        if len(text) <= _LONGEST_SHOWN and lines <= _MOST_LINES_SHOWN:
            return text
        size = f"+{lines} lines" if lines > 1 else f"{len(text)} characters"
        marker = f"[Pasted text #{len(self._texts) + 1} {size}]"
        self._texts[marker] = text
        return marker

    def unfold(self, text: str) -> str:
        """``text`` with the pasted texts in the place of their markers."""
        return _MARKER.sub(lambda found: self._texts.get(found[0], found[0]), text)


def marker_length(before_cursor: str) -> int:
    """How much one backspace deletes when a marker ends at the cursor; 0 when none does."""
    found = _LAST_MARKER.search(before_cursor)
    return len(found[0]) if found else 0


__all__ = ["PastedTexts", "marker_length"]
