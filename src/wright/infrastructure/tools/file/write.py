"""write tool implementation."""

from __future__ import annotations

from typing import Any

from ....core.text_lines import with_line_ends_of
from ....domain.gateway.execution import ExecutionPath
from ....domain.gateway.runtime_types import FileMetadata
from ....domain.model.tool import ToolResult
from ....domain.model.tool_definition import ALL_ROLES, Tool
from ....domain.model.tool_runtime import ToolRuntime
from .common import (
    _backend,
    _caused_errors,
    _describe_file_write,
    _detect_encoding,
    _must_read,
    _path_lock,
    _relative_file,
    _remembered_file_view,
    _safe_path,
    _shown_path,
    _stamp_write_view,
    _unread_or_stale,
    _write_text,
)
from .diff import edit_diff


def write_file(
    file: str,
    content: str,
    overwrite: bool = True,
    runtime: ToolRuntime | None = None,
) -> ToolResult:
    try:
        assert runtime is not None
        runtime.raise_if_cancelled()
        safe_path = _safe_path(file, runtime)

        with _path_lock(safe_path):
            runtime.raise_if_cancelled()
            existing = _backend(runtime).metadata(safe_path)
            if existing.kind == "directory":
                return ToolResult.fail("Path is a directory", code="error.path_is_folder", params={"path": _shown_path(safe_path, runtime)})

            if existing.kind != "missing" and not overwrite:
                return ToolResult.fail("File already exists", code="error.file_exists", params={"path": _shown_path(safe_path, runtime)})
            if existing.kind == "file":
                blocked = _unread_or_stale(
                    safe_path, runtime, require_complete=True
                )
                if blocked is not None:
                    return blocked

            encoding = (
                _detect_encoding(safe_path, runtime) if existing.kind == "file" else "utf-8"
            )
            viewed = (
                _remembered_file_view(runtime, safe_path)
                if existing.kind == "file"
                else None
            )
            before = viewed.content if viewed is not None else ""
            content = with_line_ends_of(before, content)
            _backend(runtime).ensure_directory(safe_path.parent)
            _write_text(safe_path, content, encoding, runtime)
            _stamp_write_view(safe_path, runtime, content)

        relative = _relative_file(safe_path, runtime)
        return ToolResult.success(
            {
                "message": "File written",
                "file": relative,
                "chars": len(content),
                **_caused_errors(safe_path, before if existing.kind == "file" else None, content, runtime),
            },
            display=edit_diff(before, content, relative),
        )
    except Exception as e:
        return ToolResult.fail(str(e))


def _proposed_change(
    args: dict[str, Any], path: ExecutionPath, now: FileMetadata, runtime: ToolRuntime
) -> dict[str, Any] | ToolResult:
    if now.kind == "directory":
        return ToolResult.fail("Path is a directory", code="error.path_is_folder", params={"path": _shown_path(path, runtime)})
    if now.kind != "missing" and not args.get("overwrite", True):
        return ToolResult.fail("File already exists", code="error.file_exists", params={"path": _shown_path(path, runtime)})
    before = ""
    if now.kind == "file":
        view = _remembered_file_view(runtime, path)
        blocked = _must_read(view, now, str(args.get("file")), require_complete=True)
        if blocked is not None:
            return blocked
        assert view is not None
        before = view.content
    return edit_diff(before, with_line_ends_of(before, str(args.get("content") or "")), path.name)


write_file_tool = Tool(
    name="write",
    roles=ALL_ROLES,
    proposed_change=_proposed_change,
    description=(
        "Create or overwrite a workspace file. Creates parent directories. "
        "Overwriting an existing file requires a complete read first. new_errors in the "
        "result lists errors this caused, also in other files."
    ),
    parameters={
        "type": "object",
        "properties": {
            "file": {
                "type": "string",
                "description": "Path relative to the session's current working directory",
            },
            "content": {
                "type": "string",
                "description": "The full content to write to the file",
            },
            "overwrite": {
                "type": "boolean",
                "description": "Whether to overwrite the file if it already exists",
                "default": True,
            },
        },
        "required": ["file", "content"],
    },
    call=lambda args, runtime: write_file(**args, runtime=runtime),
    access_descriptor=_describe_file_write,
    required_capabilities=frozenset({"execution"}),
)
