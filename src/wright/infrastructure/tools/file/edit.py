"""edit tool implementation."""

from __future__ import annotations

import hashlib
from typing import Any

from ....core.alike_text import ends_alike, keep_marks, plain, typed_alike
from ....core.text_lines import bare_lines, with_line_ends_of
from ....domain.gateway.execution import ExecutionPath
from ....domain.gateway.runtime_types import FileMetadata
from ....domain.model.tool import ToolResult
from ....domain.model.tool_definition import ALL_ROLES, Tool
from ....domain.model.tool_runtime import ToolRuntime
from .closest import closest_text
from .common import (
    _EDIT_OCCURRENCE_LIMIT,
    _EDIT_PREVIEW_LINE_CHARS,
    _EDIT_PREVIEW_RADIUS,
    _backend,
    _caused_errors,
    _describe_file_edit,
    _not_a,
    _path_lock,
    _read_text,
    _relative_file,
    _remembered_file_view,
    _safe_path,
    _stamp_write_view,
    _write_text,
)
from .diff import edit_diff
from .notebook import parse_notebook
from .proposed import likely_change


def _line_count(content: str) -> int:
    if not content:
        return 0
    return content.count("\n") + (0 if content.endswith("\n") else 1)


def _preview_lines(lines: list[str], line_no: int) -> str:
    start = max(0, line_no - 1 - _EDIT_PREVIEW_RADIUS)
    end = min(len(lines), line_no + _EDIT_PREVIEW_RADIUS)
    rows = []
    for index in range(start, end):
        text = lines[index]
        if len(text) > _EDIT_PREVIEW_LINE_CHARS:
            text = text[:_EDIT_PREVIEW_LINE_CHARS] + "…"
        rows.append(f"{index + 1}|{text}")
    return "\n".join(rows)


def _occurrences(
    content: str, needle: str, *, limit: int = _EDIT_OCCURRENCE_LIMIT
) -> tuple[list[dict[str, Any]], bool]:
    if not needle:
        return [], False
    lines = bare_lines(content)
    found: list[dict[str, Any]] = []
    start = 0
    step = max(len(needle), 1)
    truncated = False
    while True:
        index = content.find(needle, start)
        if index < 0:
            break
        if len(found) >= limit:
            truncated = True
            break
        line_no = content.count("\n", 0, index) + 1
        found.append({"line": line_no, "preview": _preview_lines(lines, line_no)})
        start = index + step
    return found, truncated


def _not_found_data(content: str, old_text: str) -> dict[str, Any]:
    stripped = old_text.strip()
    whitespace_differs = bool(
        stripped and stripped != old_text and content.count(stripped)
    )
    needle = stripped if whitespace_differs else ""
    occurrences, truncated = _occurrences(content, needle) if needle else ([], False)
    return {
        "reason": "not_found",
        "line_count": _line_count(content),
        "whitespace_differs": whitespace_differs,
        "occurrences": occurrences,
        "truncated": truncated,
    }


def _ambiguous_data(content: str, old_text: str, count: int) -> dict[str, Any]:
    occurrences, truncated = _occurrences(content, old_text)
    return {
        "reason": "ambiguous",
        "count": count,
        "occurrences": occurrences,
        "truncated": truncated,
    }


MAX_EDITS = 50
# A shorter text may well be in a file by chance.
_TELLING_CHARS = 20
_CHANGED_SINCE = "the file had changed since you last read it; read it again before you rely on its other parts"
_NOTEBOOK_HINT = "a notebook is stored as JSON: change its cells with notebook_edit"


def _normalized_edits(
    old_text: str | None, new_text: str | None, replace_all: bool, edits: list | None
) -> list[tuple[str, str, bool]] | str:
    """One shape for single and batched edits, or an error message."""
    if edits is not None:
        if old_text is not None or new_text is not None:
            return "pass either old_text/new_text or edits, not both"
        if not isinstance(edits, list) or not edits:
            return "edits must be a non-empty list"
        if len(edits) > MAX_EDITS:
            return f"at most {MAX_EDITS} edits per call"
        normalized = []
        for index, item in enumerate(edits):
            if not isinstance(item, dict) or not isinstance(item.get("old_text"), str) or not isinstance(item.get("new_text"), str):
                return f"edits[{index}] needs string old_text and new_text"
            normalized.append((item["old_text"], item["new_text"], bool(item.get("replace_all", False))))
        return normalized
    if not isinstance(old_text, str) or not isinstance(new_text, str):
        return "old_text and new_text are required (or pass edits)"
    return [(old_text, new_text, bool(replace_all))]


def _is_notebook(path: ExecutionPath, content: str) -> bool:
    return path.value.lower().endswith(".ipynb") and parse_notebook(content) is not None


def _replace_alike(content: str, old: str, new: str, every: bool) -> tuple[str, int] | None:
    """The same edit where the file has other quotes, dashes, spaces or line ends of white space, if the place is clear."""
    for places, kept in ((typed_alike(content, old), keep_marks), (ends_alike(content, old), None)):
        if len(places) > 1 and not every:
            return None
        if places:
            parts, done = [], 0
            for start, end in places:
                parts += [content[done:start], kept(content[start:end], new) if kept else new]
                done = end
            return "".join([*parts, content[done:]]), len(places)
    return None


def _apply_edits(
    content: str, planned: list[tuple[str, str, bool]], *, batched: bool, is_notebook: bool
) -> tuple[str, int] | ToolResult:
    """The new text and how much was replaced, applied in order. Any failure stands for the whole call."""
    updated = content
    replacements = 0
    for index, (old, new, every) in enumerate(planned):
        old, new = with_line_ends_of(content, old), with_line_ends_of(content, new)
        prefix = f"edits[{index}]: " if batched else ""
        if not old:
            return ToolResult.fail(f"{prefix}old_text must be non-empty")
        if old == new:
            return ToolResult.fail(f"{prefix}old_text and new_text are the same, so there is nothing to change")
        count = updated.count(old)
        if count == 0 and not is_notebook and (alike := _replace_alike(updated, old, new, every)) is not None:
            updated, applied = alike
            replacements += applied
            continue
        if count == 0:
            data = _not_found_data(updated, old)
            if batched:
                data["edit_index"] = index
            if is_notebook:
                hint = f"; {_NOTEBOOK_HINT}"
            elif old in content:
                hint = "; an earlier edit of this call had already changed it"
            elif len(new.strip()) >= _TELLING_CHARS and plain(new) in plain(content):
                hint = "; new_text is in the file already, so this edit may have been made before"
            else:
                # Of the file as it is, not as the edits before this one would leave it.
                closest = None if data["occurrences"] else closest_text(content, old)
                hint = "; data.closest is the nearest text in the file" if closest else ""
                if closest:
                    data["closest"] = closest
            return ToolResult.fail(f"{prefix}old_text not found{hint}", data=data, code="error.edit_not_found")
        if count > 1 and not every:
            data = _ambiguous_data(updated, old, count)
            if batched:
                data["edit_index"] = index
            return ToolResult.fail(
                f"{prefix}old_text found {count} times, replacement is ambiguous", data=data,
                code="error.edit_ambiguous", params={"count": count},
            )
        applied = count if every else 1
        updated = updated.replace(old, new, applied)
        replacements += applied
    if is_notebook and parse_notebook(updated) is None:
        return ToolResult.fail(f"this would break the notebook, so nothing was written; {_NOTEBOOK_HINT}")
    return updated, replacements


def edit_file(
    file: str,
    old_text: str | None = None,
    new_text: str | None = None,
    replace_all: bool = False,
    edits: list | None = None,
    runtime: ToolRuntime | None = None,
) -> ToolResult:
    try:
        assert runtime is not None
        runtime.raise_if_cancelled()
        safe_path = _safe_path(file, runtime)
        planned = _normalized_edits(old_text, new_text, replace_all, edits)
        if isinstance(planned, str):
            return ToolResult.fail(planned)
        batched = edits is not None

        with _path_lock(safe_path):
            runtime.raise_if_cancelled()
            if (now := _backend(runtime).metadata(safe_path)).kind != "file":
                return _not_a("file", safe_path, now, runtime)
            # Text that is found exactly is proof enough of knowing it, from a search for instance.
            view = _remembered_file_view(runtime, safe_path)
            content, encoding = _read_text(safe_path, runtime)
            changed = view is not None and view.digest != hashlib.sha256(content.encode("utf-8")).hexdigest()
            is_notebook = _is_notebook(safe_path, content)
            outcome = _apply_edits(content, planned, batched=batched, is_notebook=is_notebook)
            if isinstance(outcome, ToolResult):
                return outcome
            updated, replacements = outcome
            _write_text(safe_path, updated, encoding, runtime)
            seen = view is not None and view.seen_whole and not changed
            _stamp_write_view(safe_path, runtime, updated, origin="write" if seen else "edit")

        relative = _relative_file(safe_path, runtime)
        patch = edit_diff(content, updated, relative)
        return ToolResult.success(
            {
                "message": "File updated",
                "file": relative,
                "replacements": replacements,
                "additions": patch["additions"],
                "deletions": patch["deletions"],
                **({"edits": len(planned)} if batched else {}),
                **({"note": _CHANGED_SINCE} if changed else {}),
                **_caused_errors(safe_path, content, updated, runtime),
            },
            display=patch,
        )
    except Exception as e:
        return ToolResult.fail(str(e))


def _proposed_change(
    args: dict[str, Any], path: ExecutionPath, now: FileMetadata, runtime: ToolRuntime
) -> dict[str, Any] | ToolResult:
    edits = args.get("edits")
    planned = _normalized_edits(args.get("old_text"), args.get("new_text"), bool(args.get("replace_all")), edits)
    if isinstance(planned, str):
        return ToolResult.fail(planned)
    if now.kind != "file":
        return _not_a("file", path, now, runtime)
    view = _remembered_file_view(runtime, path)
    if view is not None and view.is_complete and view.untouched(now):
        outcome = _apply_edits(
            view.content, planned, batched=edits is not None, is_notebook=_is_notebook(path, view.content))
        return outcome if isinstance(outcome, ToolResult) else edit_diff(view.content, outcome[0], path.name)
    return likely_change(planned, view, path.name)


edit_file_tool = Tool(
    name="edit",
    roles=ALL_ROLES,
    proposed_change=_proposed_change,
    description=(
        "Replace exact text in an existing file. old_text must occur exactly once "
        "unless replace_all is true, and must not include the N| prefixes from "
        "read. The text may come from read or from a search result. A failed match returns the places it could mean in "
        "data.occurrences, or the nearest text in data.closest: correct old_text from it. For several changes "
        "to one file, pass edits (applied in order, all or nothing) instead of "
        "old_text/new_text. new_errors in the result lists errors this edit caused, also in other "
        "files: fix them, unless a later edit will. Prefer this for in-place edits. Use write to create a "
        "file or rewrite it whole. Both keep the encoding and the line endings a file has."
    ),
    parameters={
        "type": "object",
        "properties": {
            "file": {
                "type": "string",
                "description": "Path relative to the session's current working directory",
            },
            "old_text": {
                "type": "string",
                "description": "The exact text to replace; must match once unless replace_all is true",
            },
            "new_text": {
                "type": "string",
                "description": "The replacement text",
            },
            "replace_all": {
                "type": "boolean",
                "default": False,
                "description": "Replace every occurrence instead of requiring a unique match",
            },
            "edits": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_EDITS,
                "description": "Several replacements in one file, applied in order; if any fails nothing is written",
                "items": {
                    "type": "object",
                    "properties": {
                        "old_text": {"type": "string"},
                        "new_text": {"type": "string"},
                        "replace_all": {"type": "boolean", "default": False},
                    },
                    "required": ["old_text", "new_text"],
                },
            },
        },
        "required": ["file"],
    },
    call=lambda args, runtime: edit_file(**args, runtime=runtime),
    access_descriptor=_describe_file_edit,
    required_capabilities=frozenset({"execution"}),
)
