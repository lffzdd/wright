"""Domain gateway port for watching files and folders for changes."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol


class PathWatch(Protocol):
    """Calls ``on_change(False)`` after files under ``paths`` change, and ``on_change(True)`` if watching stops.

    Returns False when the paths cannot be watched, so the caller keeps scanning.
    """

    def __call__(self, paths: Sequence[Path], on_change: Callable[[bool], None]) -> bool:
        ...


__all__ = ["PathWatch"]
