"""Where a file has almost the text an edit asked for.

A model that copies code gets small things wrong, most often an extra
backslash before a quote or the depth of an indent. Told where the closest
text is and what differs, it can repeat the edit without reading the file again.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from difflib import get_close_matches
from typing import Any

from ....core.alike_text import plain
from ....core.text_lines import bare_lines

# A blank line or a closing bracket is everywhere and says nothing about the place.
_TELLING_CHARS = 6
_COMMON_LINE = 50
_SIMILAR_LINES = 5_000
_SHOWN_LINES = 40
_SHOWN_CHARS = 300


def _bare(line: str) -> str:
    return re.sub(r"[\s\\]+", "", plain(line))


def _short(line: str) -> str:
    return line if len(line) <= _SHOWN_CHARS else line[:_SHOWN_CHARS] + "…"


def closest_text(content: str, wanted: str) -> dict[str, Any] | None:
    """The lines of ``content`` most like ``wanted`` and the first that differs, or None when nothing is alike."""
    lines, asked = bare_lines(content), bare_lines(wanted.strip("\r\n"))
    start = _best_start([_bare(line) for line in lines], [_bare(line) for line in asked])
    if start is None:
        return None
    first, end = max(0, start), min(len(lines), start + len(asked))
    found: dict[str, Any] = {
        "start_line": first + 1,
        "end_line": end,
        "text": "\n".join(f"{index + 1}|{_short(lines[index])}" for index in range(first, min(end, first + _SHOWN_LINES))),
    }
    if end - first > _SHOWN_LINES:
        found["truncated"] = True
    for index in range(first, end):
        if lines[index] != asked[index - start]:
            found["first_difference"] = {
                "line": index + 1, "file": _short(lines[index]), "old_text": _short(asked[index - start]),
            }
            break
    return found


def _best_start(lines: list[str], asked: list[str]) -> int | None:
    """The line index where ``asked`` fits best: each line found in the file votes for one, by its length."""
    places: dict[str, list[int]] = defaultdict(list)
    for index, line in enumerate(lines):
        if len(line) >= _TELLING_CHARS:
            places[line].append(index)
    votes: Counter[int] = Counter()
    for offset, line in enumerate(asked):
        found = places.get(line, ())
        if len(found) <= _COMMON_LINE:
            for index in found:
                votes[index - offset] += len(line)
    if votes:
        return max(votes, key=lambda start: (votes[start], -start))
    longest = max(asked, key=len, default="")
    if len(longest) < _TELLING_CHARS or len(places) > _SIMILAR_LINES:
        return None
    alike = get_close_matches(longest, list(places), n=1, cutoff=0.75)
    return places[alike[0]][0] - asked.index(longest) if alike else None


__all__ = ["closest_text"]
