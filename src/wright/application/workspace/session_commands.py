"""Session-scoped workspace changes.

Routes authenticate and pass the session service. Idle checks, mutation and
checkpointing for grants live here rather than in the HTTP handler.
"""

from __future__ import annotations

from typing import Any

from ...common.errors import coded
from ..permission.resources import GrantError
from ..permission.service import PermissionConflict
from ..session_runtime.errors import SessionServiceError
from .change_lock import ChangeBusyError, change_operation
from .documents import DocumentError
from .grants import list_grants
from .journal import ChangeJournalError, SessionChangeJournal


def require_idle(service: Any) -> None:
    if service.summary().get("execution") != "idle":
        raise SessionServiceError(
            "a turn is still executing; change this when the session is idle"
        )


def _permissions(service):
    return service.runtime.permissions


def session_grants(service: Any) -> dict[str, Any]:
    control = getattr(service.runtime, "sandbox_control", None)
    return list_grants(service.runtime.session_state, _permissions(service), control.status() if control else {})


def add_grant(service: Any, resource: dict[str, Any], *, lifetime: str, expected_version: str) -> dict[str, Any]:
    permissions = _permissions(service)
    session = service.runtime.session_state
    try:
        permissions.grant_resource(session, service.runtime.agent.executor.backend, resource, lifetime, expected_version)
    except PermissionConflict:
        raise
    except (GrantError, TypeError, ValueError, OSError) as exc:
        raise SessionServiceError(str(exc)) from exc
    return session_grants(service)


def opened_paths(service: Any) -> list[dict[str, Any]]:
    """Files and folders outside the project that rules open to every tool and to sandboxed commands."""
    return [
        {"id": row["id"], "path": row["target"], "write": "file_write" in row["operations"], "lifetime": row["lifetime"]}
        for row in session_grants(service)["grants"]
        if row["resource_kind"] in {"file", "directory"} and row["tool"] == "*"
    ]


def open_path(service: Any, path: str, *, write: bool = False) -> dict[str, Any]:
    """Authorize one existing file or folder for this session."""
    backend = service.runtime.agent.executor.backend
    resolved = backend.resolve_path(path)
    kind = backend.metadata(resolved).kind
    if kind not in {"file", "directory"}:
        raise coded(SessionServiceError(f"no such file or folder: {path}"), "error.allow_missing", path=path)
    add_grant(service, {"kind": kind, "path": resolved.value, "operations": ["file_read", *(["file_write"] if write else [])]},
              lifetime="session", expected_version=session_grants(service)["version"])
    return {"path": resolved.value, "write": write}


def close_path(service: Any, path: str) -> dict[str, Any]:
    """Take back what :func:`open_path` authorized."""
    resolved = service.runtime.agent.executor.backend.resolve_path(path).value
    rows = [row for row in opened_paths(service) if row["path"] == resolved and row["lifetime"] == "session"]
    if not rows and any(row["path"] == resolved and row["lifetime"] == "run" for row in opened_paths(service)):
        raise coded(SessionServiceError(f"{resolved} was opened with --add-dir"), "error.allow_from_start", path=resolved)
    if not rows:
        raise coded(SessionServiceError(f"{resolved} is not allowed for this session"), "error.allow_unknown", path=resolved)
    for row in rows:
        revoke_grant(service, row["id"], source="session", expected_version=session_grants(service)["version"])
    return {"path": resolved}


def revoke_grant(service: Any, rule_id: str, *, source: str, expected_version: str) -> dict[str, Any]:
    permissions = _permissions(service)
    session = service.runtime.session_state
    try:
        permissions.revoke(session, rule_id, source, expected_version)
    except PermissionConflict:
        raise
    except (ValueError, OSError) as exc:
        raise SessionServiceError(str(exc)) from exc
    interactions = getattr(service, "interactions", None)
    if interactions is not None:
        for request in interactions.snapshot():
            if request.get("kind") == "permission":
                interactions.resolve(request["request_id"], "deny")
    return session_grants(service)


def move_session_rule(service: Any, identity: str, version: str, *, undo: bool) -> dict[str, Any]:
    require_idle(service)
    try:
        token = _permissions(service).move_session_rule(service.runtime.session_state, identity, version, undo=undo)
    except PermissionConflict:
        raise
    except (ValueError, OSError) as exc:
        raise SessionServiceError(str(exc)) from exc
    result = session_grants(service)
    if not undo:
        result["promotion"] = token
    return result


def sandbox_action(service: Any, action: str) -> dict[str, Any]:
    control = getattr(service.runtime, "sandbox_control", None)
    if control is None or action not in {"setup", "cleanup"}:
        raise SessionServiceError("Sandbox setup is unavailable")
    try:
        return control.initialize(cleanup=action == "cleanup")
    except RuntimeError as error:
        raise SessionServiceError(str(error)) from error


def review_action(service: Any, action: str, paths: list[str], *, confirm: bool,
                  expected_revision: str | None = None) -> dict[str, Any]:
    journal = SessionChangeJournal(service.runtime.session_state)
    try:
        if not expected_revision:
            raise ChangeJournalError("expected_revision is required; refresh the task changes first")
        with change_operation(service):
            if action == "accept":
                return journal.accept(paths, confirm=confirm, expected_revision=expected_revision)
            if action == "revert":
                return journal.revert(paths, confirm=confirm, expected_revision=expected_revision)
    except (ChangeJournalError, ChangeBusyError) as exc:
        raise SessionServiceError(str(exc)) from exc
    raise SessionServiceError("review action must be accept or revert")


def store_session_document(service: Any, filename: str, data: bytes) -> dict[str, Any]:
    try:
        return service.add_document(service.session_id, filename, data)
    except DocumentError as exc:
        raise SessionServiceError(str(exc)) from exc


__all__ = [
    "add_grant",
    "require_idle",
    "review_action",
    "revoke_grant",
    "sandbox_action",
    "session_grants",
    "store_session_document",
]
