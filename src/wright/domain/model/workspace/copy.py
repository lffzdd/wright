"""A copy of a project that is thrown away, and why there may be none."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

MAX_CHANGES = 50
_MAX_PATCH, _MAX_PATCHES = 20_000, 40_000


class ProjectCopyError(RuntimeError):
    """``reason`` is ``large``, ``system`` or ``failed``."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


def short_changes(changes: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Changed files to keep with an answer: which, how many lines, and what changed as long as that is little."""
    kept: list[dict[str, Any]] = []
    left = _MAX_PATCHES
    for change in changes:
        if len(kept) == MAX_CHANGES:
            break
        patch = str(change.get("patch") or "")
        patch = patch if len(patch) <= min(_MAX_PATCH, left) else ""
        left -= len(patch)
        kept.append({**{key: change[key] for key in ("path", "additions", "deletions")}, "patch": patch})
    return kept


__all__ = ["MAX_CHANGES", "ProjectCopyError", "short_changes"]
