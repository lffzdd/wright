"""notebook_edit tool implementation."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from ....domain.gateway.execution import ExecutionPath
from ....domain.gateway.runtime_types import FileMetadata
from ....domain.model.tool import ToolResult
from ....domain.model.tool_definition import ALL_ROLES, Tool
from ....domain.model.tool_names import NOTEBOOK_EDIT
from ....domain.model.tool_runtime import ToolRuntime
from .common import (
    _backend,
    _describe_file_edit,
    _must_read,
    _not_a,
    _path_lock,
    _read_text,
    _relative_file,
    _remembered_file_view,
    _safe_path,
    _stamp_write_view,
    _unread_or_stale,
    _write_text,
)
from .diff import edit_diff
from .notebook import Cell, Notebook, cell_name, parse_notebook, text_of

_CELL_TYPES = ("code", "markdown", "raw")
_MODES = ("replace", "insert", "delete")
_NOT_A_NOTEBOOK = "Not a Jupyter notebook of format 4; change it with edit"


def _stored(notebook: Notebook, source: str) -> str | list[str]:
    """Source in the form the notebook keeps it: a list of lines on disk, unless this one uses strings."""
    if notebook.cells and all(isinstance(cell["source"], str) for cell in notebook.cells):
        return source
    return source.splitlines(keepends=True)


def _new_cell(notebook: Notebook, kind: str, source: str) -> Cell:
    # The order Jupyter saves the keys in.
    cell: Cell = {"cell_type": kind}
    if kind == "code":
        cell["execution_count"] = None
    if notebook.has_ids:
        cell["id"] = uuid4().hex[:8]
    cell["metadata"] = {}
    if kind == "code":
        cell["outputs"] = []
    cell["source"] = _stored(notebook, source)
    return cell


def _replaced(notebook: Notebook, cell: Cell, kind: str, source: str) -> Cell:
    """The cell with new source. Results of the old code are dropped, as they are no longer its results."""
    if kind == cell.get("cell_type"):
        changed = {**cell, "source": _stored(notebook, source)}
        return {**changed, "execution_count": None, "outputs": []} if kind == "code" else changed
    fresh = _new_cell(notebook, kind, source)
    return {**fresh, **{key: cell[key] for key in ("id", "metadata") if key in cell}}


def _apply(notebook: Notebook, cell_id: str | None, source: str, kind: str | None, mode: str) -> tuple[str, str, str]:
    """Change the notebook; returns the cell's name and its text before and after. Raises ValueError."""
    cells = notebook.cells
    if mode == "insert":
        try:
            index = notebook.find(cell_id) + 1 if cell_id else 0
        except ValueError as exc:
            raise ValueError(f"{exc}. To insert, cell_id names the cell the new one goes after; its own id is made up for it") from exc
        cells.insert(index, _new_cell(notebook, kind or "code", source))
        return cell_name(cells[index], index), "", source
    if not cell_id:
        raise ValueError(f"cell_id is required to {mode} a cell")
    index = notebook.find(cell_id)
    cell = cells[index]
    before = text_of(cell["source"])
    if mode == "delete":
        del cells[index]
        return cell_name(cell, index), before, ""
    kind = kind or str(cell.get("cell_type"))
    if source == before and kind == cell.get("cell_type"):
        raise ValueError("the cell already has this source")
    cells[index] = _replaced(notebook, cell, kind, source)
    return cell_name(cells[index], index), before, source


def _wrong_arguments(new_source: str | None, cell_type: str | None, edit_mode: str) -> str:
    if edit_mode not in _MODES:
        return f"edit_mode must be one of {', '.join(_MODES)}"
    if cell_type is not None and cell_type not in _CELL_TYPES:
        return f"cell_type must be one of {', '.join(_CELL_TYPES)}"
    if edit_mode != "delete" and not isinstance(new_source, str):
        return f"new_source is required to {edit_mode} a cell"
    return ""


def _cell_diff(before: str, after: str, file: str) -> dict[str, Any]:
    # A cell has no newline at its end, which is worth no remark in the diff.
    return edit_diff(*(f"{text}\n" if text else "" for text in (before, after)), file)


def edit_notebook(
    file: str,
    cell_id: str | None = None,
    new_source: str | None = None,
    cell_type: str | None = None,
    edit_mode: str = "replace",
    runtime: ToolRuntime | None = None,
) -> ToolResult:
    try:
        assert runtime is not None
        runtime.raise_if_cancelled()
        if wrong := _wrong_arguments(new_source, cell_type, edit_mode):
            return ToolResult.fail(wrong)
        safe_path = _safe_path(file, runtime)
        with _path_lock(safe_path):
            runtime.raise_if_cancelled()
            if (now := _backend(runtime).metadata(safe_path)).kind != "file":
                return ToolResult.fail(_not_a("file", safe_path, now))
            unread = _unread_or_stale(safe_path, runtime)
            if unread is not None:
                return unread
            content, encoding = _read_text(safe_path, runtime)
            notebook = parse_notebook(content)
            if notebook is None:
                return ToolResult.fail(_NOT_A_NOTEBOOK)
            try:
                name, before, after = _apply(notebook, cell_id, new_source or "", cell_type, edit_mode)
            except ValueError as exc:
                return ToolResult.fail(str(exc))
            updated = notebook.dump()
            _write_text(safe_path, updated, encoding, runtime)
            _stamp_write_view(safe_path, runtime, updated)
        relative = _relative_file(safe_path, runtime)
        patch = _cell_diff(before, after, relative)
        return ToolResult.success(
            {
                "message": {"replace": "Cell replaced", "insert": "Cell inserted", "delete": "Cell deleted"}[edit_mode],
                "file": relative,
                "cell_id": name,
                "cell_count": len(notebook.cells),
                "additions": patch["additions"],
                "deletions": patch["deletions"],
            },
            display=patch,
        )
    except Exception as e:
        return ToolResult.fail(str(e))


def _approval_preview(args: dict[str, Any]) -> dict[str, str]:
    mode, cell = args.get("edit_mode") or "replace", args.get("cell_id")
    if mode == "delete":
        return {"preview": f"delete cell {cell}"}  # the change itself is shown as a diff
    where = (f"after cell {cell}" if cell else "as the first cell") if mode == "insert" else f"cell {cell}"
    kind = f" ({args['cell_type']})" if args.get("cell_type") else ""
    return {"preview": f"{mode} {where}{kind}"}


def _proposed_change(
    args: dict[str, Any], path: ExecutionPath, now: FileMetadata, runtime: ToolRuntime
) -> dict[str, Any] | ToolResult:
    mode, source, kind = args.get("edit_mode") or "replace", args.get("new_source"), args.get("cell_type")
    if wrong := _wrong_arguments(source, kind, mode):
        return ToolResult.fail(wrong)
    if now.kind != "file":
        return ToolResult.fail(_not_a("file", path, now))
    view = _remembered_file_view(runtime, path)
    blocked = _must_read(view, now, str(args.get("file")))
    if blocked is not None:
        return blocked
    assert view is not None
    # Reading keeps the whole notebook, also when only some cells were shown.
    notebook = parse_notebook(view.content)
    if notebook is None:
        failed = _NOT_A_NOTEBOOK
    else:
        try:
            _name, before, after = _apply(notebook, args.get("cell_id"), source or "", kind, mode)
            return _cell_diff(before, after, path.name)
        except ValueError as exc:
            failed = str(exc)
    if view.untouched(now):
        return ToolResult.fail(failed)
    return _cell_diff("", source or "", path.name)  # it changed since; the call will see what is there now


notebook_edit_tool = Tool(
    name=NOTEBOOK_EDIT,
    roles=ALL_ROLES,
    defer_to_model=True,
    approval_details=lambda args, cwd: _approval_preview(args),
    proposed_change=_proposed_change,
    description=(
        "Replace, insert or delete one cell of a Jupyter notebook (.ipynb). Call read on "
        "the notebook first; it shows the id of each cell. A replaced code cell loses its "
        "old outputs. Nothing is run: to refresh outputs, run the notebook with a shell "
        "command such as jupyter nbconvert --execute --inplace. Create a new notebook with write."
    ),
    parameters={
        "type": "object",
        "properties": {
            "file": {"type": "string", "description": "Path relative to the session's current working directory"},
            "cell_id": {
                "type": "string",
                "description": "Id of the cell as read shows it; with insert, the cell to insert after (omit to insert at the top)",
            },
            "new_source": {"type": "string", "description": "The whole new text of the cell; not used by delete"},
            "cell_type": {
                "type": "string", "enum": list(_CELL_TYPES),
                "description": "Defaults to the cell's present type, or code for a new cell",
            },
            "edit_mode": {"type": "string", "enum": list(_MODES), "default": "replace"},
        },
        "required": ["file"],
    },
    call=lambda args, runtime: edit_notebook(**args, runtime=runtime),
    access_descriptor=_describe_file_edit,
    required_capabilities=frozenset({"execution"}),
)
