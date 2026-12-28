"""Push, pull request, merge and clean-up of the branch a session works on."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ...application.workspace.change_lock import ChangeBusyError
from ...application.workspace.changes import DiffError
from ...domain.model.workspace.worktree import WorktreeError
from ..session_handle import RuntimeManagerError
from ..session_operations import run_on_session
from .errors import error_detail


class CommitRequest(BaseModel):
    # Empty: what is not committed stays that way.
    message: str = Field(default="", max_length=10_000)


class PullRequestRequest(BaseModel):
    title: str = Field(min_length=1, max_length=256)
    body: str = Field(default="", max_length=60_000)
    draft: bool = False
    include_uncommitted: bool = False


class ResolveRequest(BaseModel):
    thread: str = Field(min_length=1, max_length=200)


class MergeRequest(BaseModel):
    # The commit the user saw the checks of.
    commit: str = Field(min_length=40, max_length=64)


def add_branch_routes(router: APIRouter, manager: Any, require: Callable[[Request], None]) -> None:
    def run(request: Request, session_id: str, name: str, /, *args: Any, **kwargs: Any) -> Any:
        return on(manager.get, request, session_id, name, *args, **kwargs)

    def on(find: Callable[[str], Any], request: Request, session_id: str, name: str, *args: Any, **kwargs: Any) -> Any:
        require(request)
        try:
            return run_on_session(find(session_id), name, *args, **kwargs)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc
        except (DiffError, ChangeBusyError, OSError) as exc:
            raise HTTPException(status_code=409, detail=error_detail(exc)) from exc

    @router.get("/sessions/{session_id}/branch")
    def branch(session_id: str, request: Request) -> dict[str, Any]:
        return on(manager.reader, request, session_id, "branch")

    @router.post("/sessions/{session_id}/branch/push")
    def push(session_id: str, body: CommitRequest, request: Request) -> dict[str, Any]:
        return run(request, session_id, "push_branch", body.message)

    @router.post("/sessions/{session_id}/branch/message")
    def message(session_id: str, request: Request) -> dict[str, str]:
        """A commit message written by the small model."""
        return run(request, session_id, "describe_commit")

    @router.post("/sessions/{session_id}/branch/merge")
    def merge(session_id: str, body: CommitRequest, request: Request) -> dict[str, Any]:
        return run(request, session_id, "merge_locally", body.message)

    @router.post("/sessions/{session_id}/branch/finish")
    def finish(session_id: str, request: Request) -> dict[str, Any]:
        """Archive the session and remove its worktree and branch, once the work is merged."""
        require(request)
        try:
            result = manager.finish(session_id)
        except (RuntimeManagerError, ValueError, WorktreeError) as exc:
            raise HTTPException(status_code=409, detail=error_detail(exc)) from exc
        return {"removed": result.removed, "reason": result.reason, "path": str(result.path)}

    @router.get("/sessions/{session_id}/pull-request")
    def pull_request(session_id: str, request: Request) -> dict[str, Any]:
        return on(manager.reader, request, session_id, "pull_request")

    @router.post("/sessions/{session_id}/pull-request")
    def open_pull_request(session_id: str, body: PullRequestRequest, request: Request) -> dict[str, Any]:
        return run(request, session_id, "open_pull_request", body.title, body.body,
                   draft=body.draft, include_uncommitted=body.include_uncommitted)

    @router.post("/sessions/{session_id}/pull-request/text")
    def describe(session_id: str, request: Request) -> dict[str, str]:
        """A title and description written by the small model."""
        return run(request, session_id, "describe_pull_request")

    @router.get("/sessions/{session_id}/pull-request/problems")
    def problems(session_id: str, request: Request, kind: Literal["checks", "comments"]) -> dict[str, str]:
        return run(request, session_id, "pull_request_problems", kind)

    @router.post("/sessions/{session_id}/pull-request/resolve")
    def resolve(session_id: str, body: ResolveRequest, request: Request) -> dict[str, Any]:
        return run(request, session_id, "resolve_remark", body.thread)

    @router.post("/sessions/{session_id}/pull-request/merge")
    def merge_pull_request(session_id: str, body: MergeRequest, request: Request) -> dict[str, Any]:
        return run(request, session_id, "merge_pull_request", body.commit)


__all__ = ["add_branch_routes"]
