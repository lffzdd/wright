"""The operations interfaces offer on an open session, by name.

An interface runs them through ``run_on_session``. When another process runs
the session, that one looks the name up in the same table, so an operation
behaves the same wherever the session is. Arguments and results are plain JSON
values, plus bytes; files are given by their path on this computer.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..application.permission.service import PermissionConflict
from ..application.session.sharing import SessionOperations
from ..application.session_runtime.errors import (
    SessionClosedError,
    SessionUnreachableError,
)
from ..application.workspace.branch import (
    branch_state,
    describe_commit,
    describe_pull_request,
    merge_locally,
    merge_pull_request,
    merged_commit,
    open_pull_request,
    pull_request,
    pull_request_problems,
    push_branch,
    resolve_remark,
    update_base,
)
from ..application.workspace.change_lock import ChangeBusyError
from ..application.workspace.changes import (
    ChangeConflict,
    DiffError,
    change_patch,
    git_action,
    list_changes,
)
from ..application.workspace.journal import SessionChangeJournal
from ..application.workspace.session_commands import (
    add_grant,
    move_session_rule,
    review_action,
    revoke_grant,
    sandbox_action,
    session_grants,
)
from ..application.workspace.timeline import last_turn_changes, last_turn_patch
from .run_report import report_run
from .session_handle import RuntimeManagerError, session_handle

# Methods of SessionHandle whose arguments and results can cross as they are.
_HANDLE_METHODS = (
    "blocks", "cancel", "cancel_all", "change_goal", "cancel_queued", "cancel_subagent", "command_status", "context_detail",
    "context_request", "reconnect_mcp_server", "recorded_request", "remove_attachment", "respond", "rewind", "rewind_files",
    "set_blocks", "set_effort", "set_execution_policy", "set_mcp_server", "set_model", "set_skill", "set_work", "skills", "snapshot", "start_plan",
    "merge_subagent", "message_subagent", "stop_background", "subagent_timeline", "submit", "summary", "trust_mcp_server", "trust_project_hooks", "turn_requests", "upload_attachment", "upload_document",
)


def _method(name: str) -> Callable[..., Any]:
    return lambda handle, /, *args, **kwargs: getattr(handle, name)(*args, **kwargs)


def _on_service(action: Callable[..., Any]) -> Callable[..., Any]:
    return lambda handle, /, *args, **kwargs: action(handle.service, *args, **kwargs)


def _on_runtime(action: Callable[..., Any]) -> Callable[..., Any]:
    return lambda handle, /, *args, **kwargs: action(handle.runtime, *args, **kwargs)


def _grant_change(action: Callable[..., Any]) -> Callable[..., Any]:
    """A rejected change returns the rules as they are now, read where the session runs."""

    def run(handle: Any, /, *args: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return {"result": action(handle.service, *args, **kwargs)}
        except PermissionConflict as exc:
            return {"conflict": str(exc), "latest": session_grants(handle.service)}

    return run


def _file(find: str, describe: Callable[[Any], dict[str, Any]]) -> Callable[..., dict[str, Any]]:
    def run(handle: Any, file_id: str) -> dict[str, Any]:
        record, path = getattr(handle, find)(file_id)
        return {"path": str(path), **describe(record)}

    return run


def _journal(action: str) -> Callable[..., Any]:
    return lambda handle, *args: getattr(SessionChangeJournal(handle.runtime.session_state), action)(*args)


def _reject_command(handle: Any, command_id: str, reason: str) -> None:
    handle.publisher.publish("command.rejected", {"command_id": command_id, "reason": reason})


# name -> what to run with the session's handle
_OPERATIONS: dict[str, Callable[..., Any]] = {
    **{name: _method(name) for name in _HANDLE_METHODS},
    "attachment_file": _file(
        "attachment_path", lambda record: {"media_type": record.media_type, "filename": record.filename},
    ),
    "attachment_thumbnail": _file("attachment_thumbnail_path", lambda _record: {"media_type": "image/webp"}),
    "artifact_file": _file("artifact_path", lambda ref: {"media_type": ref.media_type, "filename": ref.name}),
    "changes": lambda handle, scope, patches=False: list_changes(handle.runtime.project_context, scope, patches),
    "change_patch": lambda handle, path, scope: change_patch(handle.runtime.project_context, path, scope),
    "change_action": _on_service(git_action),
    "branch": _on_service(branch_state),
    "push_branch": _on_service(push_branch),
    "merge_locally": _on_service(merge_locally),
    "open_pull_request": _on_service(open_pull_request),
    "describe_commit": _on_service(describe_commit),
    "describe_pull_request": _on_service(describe_pull_request),
    "pull_request": _on_service(pull_request),
    "pull_request_problems": _on_service(pull_request_problems),
    "resolve_remark": _on_service(resolve_remark),
    "merge_pull_request": _on_service(merge_pull_request),
    "merged_commit": _on_service(merged_commit),
    "update_base": _on_service(update_base),
    "grants": _on_service(session_grants),
    "add_grant": _grant_change(add_grant),
    "revoke_grant": _grant_change(revoke_grant),
    "move_grant": _grant_change(move_session_rule),
    "sandbox": _on_service(sandbox_action),
    "review": _journal("projection"),
    "review_patch": _journal("patch"),
    "turn_changes": lambda handle: last_turn_changes(handle.runtime.session_state),
    "turn_patch": lambda handle, path: last_turn_patch(handle.runtime.session_state, path),
    "review_action": _on_service(review_action),
    "reject_command": _reject_command,
    "report_run": report_run,
}


def run_on_session(handle: Any, name: str, /, *args: Any, **kwargs: Any) -> Any:
    """Run an operation where the session is: here, or in the process that has it."""
    if isinstance(handle, AttachedHandle):
        return handle.run(name, *args, **kwargs)
    return _OPERATIONS[name](handle, *args, **kwargs)


def _on_open_session(operation: Callable[..., Any]) -> Callable[..., Any]:
    return lambda opened, /, *args, **kwargs: operation(session_handle(opened), *args, **kwargs)


_SHARED = SessionOperations(
    table={name: _on_open_session(operation) for name, operation in _OPERATIONS.items()},
    errors={error.__name__: error for error in (RuntimeManagerError, DiffError, ChangeConflict, ChangeBusyError)},
)


def session_operations() -> SessionOperations:
    return _SHARED


class AttachedHandle:
    """``SessionHandle`` for a session that another process runs, or ran when it was opened here."""

    def __init__(self, session: Any) -> None:
        self.session = session

    @property
    def runtime(self) -> Any:
        return self.session.runtime

    @property
    def service(self) -> Any:
        return self.session.service

    @property
    def publisher(self) -> Any:
        return self.session.publisher

    @property
    def interactions(self) -> Any:
        return self.session.interactions

    @property
    def session_id(self) -> str:
        return self.session.session_id

    @property
    def closed(self) -> bool:
        return self.session.service.closed

    @property
    def execution_root(self) -> Path:
        return self.session.execution_root

    def run(self, name: str, /, *args: Any, **kwargs: Any) -> Any:
        try:
            return self.session.run(name, *args, **kwargs)
        except SessionUnreachableError as exc:
            raise RuntimeManagerError(str(exc), status_code=503) from exc
        except SessionClosedError as exc:
            raise RuntimeManagerError(str(exc), status_code=404) from exc

    def close(self) -> bool:
        return self.session.close(wait_timeout=5)

    def __getattr__(self, name: str) -> Any:
        if name in _HANDLE_METHODS:
            return lambda *args, **kwargs: self.run(name, *args, **kwargs)
        raise AttributeError(name)


__all__ = ["AttachedHandle", "run_on_session", "session_operations"]
