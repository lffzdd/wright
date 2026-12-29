"""Changing or reading a file that someone else has open for a moment.

Windows refuses to delete or replace a file while someone reads it, and to open
one that is just being replaced. Both last milliseconds, so trying again is the
answer; elsewhere nothing changes.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from typing import TypeVar

_T = TypeVar("_T")
_IN_USE = frozenset({5, 32})  # ERROR_ACCESS_DENIED (from a replace) and ERROR_SHARING_VIOLATION
_PATIENCE = 2.0
_WINDOWS = os.name == "nt"


def once_free(change: Callable[[], _T]) -> _T:
    """Run ``change``, again for a while when the file is in use. Any other error is raised at once."""
    deadline = time.monotonic() + _PATIENCE
    pause = 0.005
    while True:
        try:
            return change()
        except PermissionError as exc:
            if not _in_use(exc) or time.monotonic() >= deadline:
                raise
        time.sleep(pause)
        pause = min(pause * 2, 0.1)


def _in_use(exc: PermissionError) -> bool:
    code = getattr(exc, "winerror", None)
    # ``open`` gives no Windows code, only that it was not permitted.
    return code in _IN_USE or (_WINDOWS and code is None)


__all__ = ["once_free"]
