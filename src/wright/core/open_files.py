"""Changing a file that another process may have open for a moment.

Windows refuses to delete or replace a file while someone reads it. Such reads
last milliseconds, so trying again is the answer; elsewhere nothing changes.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TypeVar

_T = TypeVar("_T")
_IN_USE = frozenset({5, 32})  # ERROR_ACCESS_DENIED (from a replace) and ERROR_SHARING_VIOLATION
_PATIENCE = 2.0


def once_free(change: Callable[[], _T]) -> _T:
    """Run ``change``, again for a while when the file is in use. Any other error is raised at once."""
    deadline = time.monotonic() + _PATIENCE
    pause = 0.005
    while True:
        try:
            return change()
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in _IN_USE or time.monotonic() >= deadline:
                raise
        time.sleep(pause)
        pause = min(pause * 2, 0.1)


__all__ = ["once_free"]
