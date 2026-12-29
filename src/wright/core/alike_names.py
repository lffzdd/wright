"""Which of the names that are there somebody may have meant by one that is not.

The order is that of OpenCode's ``read``: another case, another ending, one
inside the other, a slip of the keyboard.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import PurePath


def alike_names(names: Iterable[str], wanted: str, most: int = 3) -> list[str]:
    asked = wanted.lower()
    stem = PurePath(asked).stem
    slips = 0 if len(stem) < 3 else 1 if len(stem) < 5 else 2

    def rank(name: str) -> int | None:
        name = name.lower()
        found = PurePath(name).stem
        if name == asked:
            return 1
        if found == stem:
            return 2
        if min(len(found), len(stem)) >= 3 and (found in stem or stem in found):
            return 3
        if slips and abs(len(found) - len(stem)) <= slips and _slips(found, stem) <= slips:
            return 4
        return None

    ranked = [(place, _slips(name.lower(), asked), name) for name in names if name != wanted and (place := rank(name))]
    return [name for _, _, name in sorted(ranked)[:most]]


def _slips(one: str, other: str) -> int:
    """How many letters have to be put in, left out or changed to get from one to the other."""
    before = list(range(len(other) + 1))
    for row, letter in enumerate(one, 1):
        now = [row]
        for column, wanted in enumerate(other, 1):
            now.append(min(before[column] + 1, now[-1] + 1, before[column - 1] + (letter != wanted)))
        before = now
    return before[-1]


__all__ = ["alike_names"]
