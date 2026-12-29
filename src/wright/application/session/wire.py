"""How calls on a session are written when they cross to another process.

A call names an operation and carries plain JSON values, with bytes marked as
such. A failure keeps its type, text and display code, so the caller sees the
same error as if the session were open in its own process.
"""

from __future__ import annotations

import base64
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...common.errors import coded, error_display
from ...domain.model.workspace.worktree import WorktreeError
from ..permission.service import PermissionConflict
from ..session_runtime.errors import SessionClosedError, SessionServiceError
from ..workspace.change_lock import ChangeBusyError
from ..workspace.changes import ChangeConflict
from ..workspace.documents import DocumentError
from ..workspace.journal import ChangeJournalError
from ..workspace.schedule_api import ScheduleApiError

# What a caller may use of an open session besides following it. Nothing here
# returns a credential, and closing is not here: a caller only leaves.
SERVICE_OPERATIONS = frozenset({
    "activity", "add_attachment", "add_document", "background_tasks", "blocks", "cancel_queued", "cancel_subagent", "merge_subagent", "message_subagent", "close_path", "command_status",
    "context_usage", "history", "mcp_servers", "model_choices", "open_path", "opened_paths", "queued_messages", "reconnect_mcp_server", "relabel", "remove_attachment",
    "respond_interaction", "rewind", "rewind_files", "rewind_points", "session_changes", "set_blocks", "set_effort", "set_execution_policy",
    "set_mcp_server", "set_model", "set_skill", "set_work", "skills", "stage_reference", "staged_references", "start_plan",
    "run_user_command", "stop_all", "stop_background", "change_goal", "stop_current", "subagent_timeline", "submit", "summary", "take_back", "touch",
    "project_hooks", "trust_mcp_server", "trust_project_hooks", "view", "works",
})

_BYTES = "$bytes"
_ERRORS: dict[str, type[Exception]] = {
    error.__name__: error for error in (
        SessionServiceError, SessionClosedError, PermissionConflict, ChangeBusyError, ChangeConflict,
        ChangeJournalError, DocumentError, ScheduleApiError, WorktreeError, ValueError, KeyError, TypeError, OSError,
    )
}
# Plain attributes some errors carry for the interface that shows them.
_ERROR_FIELDS = ("kind", "status_code")


def pack(value: Any) -> Any:
    if isinstance(value, (bytes, bytearray)):
        return {_BYTES: base64.b64encode(value).decode("ascii")}
    if isinstance(value, Mapping):
        return {str(key): pack(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [pack(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    return value


def unpack(value: Any) -> Any:
    if isinstance(value, dict):
        if len(value) == 1 and isinstance(value.get(_BYTES), str):
            return base64.b64decode(value[_BYTES])
        return {key: unpack(item) for key, item in value.items()}
    if isinstance(value, list):
        return [unpack(item) for item in value]
    return value


def pack_error(error: BaseException, extra: Mapping[str, type[Exception]] | None = None) -> dict[str, Any]:
    known = {**_ERRORS, **(extra or {})}
    name = next((cls.__name__ for cls in type(error).__mro__ if known.get(cls.__name__) is cls), "")
    code, params = error_display(error)
    # KeyError prints its argument quoted; the argument itself makes the same error again.
    text = str(error.args[0]) if isinstance(error, KeyError) and error.args else str(error)
    return {
        "type": name, "message": text or type(error).__name__, "code": code, "params": params,
        "fields": {
            name: value for name in _ERROR_FIELDS
            if isinstance(value := getattr(error, name, None), (str, int)) and not isinstance(value, bool)
        },
    }


def unpack_error(value: Any, extra: Mapping[str, type[Exception]] | None = None) -> Exception:
    value = value if isinstance(value, dict) else {}
    cls = {**_ERRORS, **(extra or {})}.get(str(value.get("type")), SessionServiceError)
    error = cls(str(value.get("message") or "the other Wright process could not do this"))
    for name, item in (value.get("fields") or {}).items():
        if name in _ERROR_FIELDS:
            setattr(error, name, item)
    if value.get("code"):
        coded(error, str(value["code"]), **(value.get("params") or {}))
    return error


__all__ = ["SERVICE_OPERATIONS", "pack", "pack_error", "unpack", "unpack_error"]
