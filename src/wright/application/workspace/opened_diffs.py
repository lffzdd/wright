"""Which diffs a list of changes brings along, for a view that opens them at once."""

from __future__ import annotations

FILE_LINES = 400
FILE_BYTES = 100_000
TOTAL_LINES = 3000


class OpenedDiffs:
    """Counts what the view already has to show: a long diff, and those after enough others, stay closed."""

    def __init__(self) -> None:
        self._lines_left = TOTAL_LINES

    def takes(self, patch: str, changed_lines: int) -> bool:
        if not patch or changed_lines > min(FILE_LINES, self._lines_left) or len(patch) > FILE_BYTES:
            return False
        self._lines_left -= changed_lines
        return True


__all__ = ["OpenedDiffs"]
