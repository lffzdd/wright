"""What an edit or write is about to change, for the person who has to allow it.

Nothing is read for this: a file has to be read before it is changed, so its
text is known already. If it changed on disk since, the call fails by itself.
"""

from __future__ import annotations

import re
from pathlib import PurePath
from typing import Any

from ....domain.gateway.execution import ExecutionPath
from ....domain.model.tool_runtime import ToolRuntime
from .common import _remembered_file_view
from .diff import edit_diff

_HUNK = re.compile(r"^@@ -(\d+)(,\d+)? \+(\d+)(,\d+)? @@", re.MULTILINE)


def proposed_write(args: dict[str, Any], path: ExecutionPath, runtime: ToolRuntime) -> dict[str, Any]:
    view = _remembered_file_view(runtime, path)
    before = view.content if view is not None and view.is_complete else ""
    return edit_diff(before, str(args.get("content") or ""), PurePath(path.value).name)


def proposed_edit(planned: list[tuple[str, str, bool]], path: ExecutionPath, runtime: ToolRuntime) -> dict[str, Any]:
    name = PurePath(path.value).name
    view = _remembered_file_view(runtime, path)
    before = updated = view.content if view is not None else ""
    for old, new, every in planned:
        if not old or old not in updated:
            return _pieces(planned, name)
        updated = updated.replace(old, new, -1 if every else 1)
    change = edit_diff(before, updated, name)
    # The model may have read only a part of the file; the numbers are those of the file.
    skipped = (view.start_line or 1) - 1 if view is not None else 0
    if skipped:
        change["diff"] = _HUNK.sub(
            lambda at: f"@@ -{int(at[1]) + skipped}{at[2] or ''} +{int(at[3]) + skipped}{at[4] or ''} @@", change["diff"])
    return change


def _pieces(planned: list[tuple[str, str, bool]], name: str) -> dict[str, Any]:
    """The replaced and the new text alone, when their place in the file is not known."""
    changes = [edit_diff(old, new, name) for old, new, _every in planned]
    lines = [
        line for change in changes for line in change["diff"].splitlines(keepends=True)[2:] if not line.startswith("@@ ")
    ]
    return {
        "diff": "".join(lines),
        "additions": sum(change["additions"] for change in changes),
        "deletions": sum(change["deletions"] for change in changes),
        "diff_truncated": any(change["diff_truncated"] for change in changes),
    }


__all__ = ["proposed_edit", "proposed_write"]
