"""An edit as a diff when the whole current text of the file is not known."""

from __future__ import annotations

import re
from typing import Any

from ....core.text_lines import file_lines
from .common import FileView, _with_line_ends_of
from .diff import edit_diff

_HUNK = re.compile(r"^@@ -(\d+)(,\d+)? \+(\d+)(,\d+)? @@", re.MULTILINE)


def likely_change(planned: list[tuple[str, str, bool]], view: FileView | None, name: str) -> dict[str, Any]:
    """From the part of the file that was read, if any, with the line numbers of the file."""
    if view is None:
        return _pieces(planned, name)
    updated = view.content
    for old, new, every in planned:
        old, new = _with_line_ends_of(view.content, old), _with_line_ends_of(view.content, new)
        if not old or old not in updated:
            return _pieces(planned, name)
        updated = updated.replace(old, new, -1 if every else 1)
    change = edit_diff(view.content, updated, name)
    if skipped := (view.start_line or 1) - 1:
        change["diff"] = _HUNK.sub(
            lambda at: f"@@ -{int(at[1]) + skipped}{at[2] or ''} +{int(at[3]) + skipped}{at[4] or ''} @@", change["diff"])
    return change


def _pieces(planned: list[tuple[str, str, bool]], name: str) -> dict[str, Any]:
    """The replaced and the new text alone, when their place in the file is not known."""
    changes = [edit_diff(old, new, name) for old, new, _every in planned]
    lines = [
        line for change in changes for line in file_lines(change["diff"])[2:] if not line.startswith("@@ ")
    ]
    return {
        "diff": "".join(lines),
        "additions": sum(change["additions"] for change in changes),
        "deletions": sum(change["deletions"] for change in changes),
        "diff_truncated": any(change["diff_truncated"] for change in changes),
    }


__all__ = ["likely_change"]
