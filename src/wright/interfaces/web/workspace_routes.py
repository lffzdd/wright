"""Workspace, review, memory, and schedule routes.

Handlers validate HTTP input and call application services. They do not
decide permission, memory, or schedule rules themselves.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ...application.composition.memory_assembly import assemble_memory_service
from ...application.composition.old_reminders import move_old_reminders
from ...application.composition.run_refusals import allow_refused, refusals_of_run
from ...application.composition.settings import open_in_editor, skill_switches
from ...application.composition.stores import open_autonomy_store, skill_store
from ...application.composition.work_recent import (
    question_of,
    recent_of_works,
    runs_beside,
    see_run,
)
from ...application.permission.defaults import PermissionDefaultsError
from ...application.session.dispatch import SLASH_COMMANDS
from ...application.session_runtime.errors import SessionServiceError
from ...application.workspace.catalog import WorkspaceCatalogError
from ...application.workspace.changes import DiffError, list_changes
from ...application.workspace.clone import CloneError, clone_repository
from ...application.workspace.documents import DocumentError
from ...application.workspace.files import (
    PathRejected,
    list_directory,
    picture,
    read_text,
)
from ...application.workspace.folders import FolderBrowseError, browse_folders
from ...application.workspace.git_status import summarize_git
from ...application.workspace.journal import ChangeJournalError
from ...application.workspace.memory_view import (
    MemoryViewError,
    confirm_fact,
    create_fact,
    forget,
    item_changes,
    project_memory,
    revert_change,
    update_fact,
    update_matter,
)
from ...application.workspace.schedule_api import (
    ScheduleApiError,
    create_schedule,
    list_project_schedules,
    list_runs,
    project_action,
)
from ...application.workspace.search import (
    resolve_file_references,
    search_content,
    search_files,
    search_symbols,
    search_tasks,
)
from ...application.workspace.skill_files import (
    SkillConflict,
    SkillFileError,
    delete_skill,
    get_skill,
    list_skills,
    save_skill,
)
from ...core.paths import project_id
from ...domain.gateway.file_opener import FileOpenError
from ...domain.model.workspace.project import ProjectContext
from ..command_names import session_commands
from ..session_operations import run_on_session
from ..skill_text import localized_skills
from .auth import BootstrapAuth
from .errors import error_detail
from .runtime_manager import RuntimeManager, RuntimeManagerError


class SwitchBranchRequest(BaseModel):
    branch: str = Field(min_length=1, max_length=250)
    create: bool = False


class WorkspaceCreate(BaseModel):
    path: str


class WorkspaceSelect(BaseModel):
    project_id: str


class WorkspaceSessionBody(BaseModel):
    environment: str | None = None
    # What a new worktree starts from; empty for what is checked out.
    branch: str = ""
    model: str | None = None
    work: str = ""
    prompt: str | None = None
    resume: str | None = None
    continue_latest: bool = False
    client_request_id: str | None = None
    command_id: str | None = None
    references: list[dict[str, Any]] = Field(default_factory=list)
    attachment_ids: list[str] = Field(default_factory=list)
    document_ids: list[str] = Field(default_factory=list)
    interaction_mode: str | None = None
    permission_mode: str | None = None
    execution_mode: Literal["sandbox", "host"] | None = None
    # On the workbench: in no list, and gone with the page.
    trial: bool = False


class PolicyBody(BaseModel):
    interaction_mode: str | None = None
    permission_mode: str | None = None
    execution_mode: Literal["sandbox", "host"] | None = None


class ResolveFilesBody(BaseModel):
    candidates: list[str] = Field(default_factory=list)
    context_paths: list[str] = Field(default_factory=list)


class OpenFileBody(BaseModel):
    path: str = Field(min_length=1)
    line: int | None = Field(default=None, ge=1)
    project_id: str | None = None
    editor: Literal["auto", "vscode", "cursor", "windsurf", "zed", "sublime"] | None = None


class StartPlanBody(BaseModel):
    prompt: str = Field(min_length=1)
    command_id: str = Field(min_length=1)
    permission_mode: Literal["default", "acceptEdits", "auto", "bypass"] | None = None


class ConfirmBody(BaseModel):
    confirm: bool = False
    paths: list[str] = Field(default_factory=list)


class ReviewBody(ConfirmBody):
    expected_revision: str = Field(min_length=1)


class RevokeBody(BaseModel):
    source: Literal["session", "project", "user"]
    expected_version: str


class MoveRuleBody(BaseModel):
    expected_version: str = Field(min_length=1)
    confirm: Literal[True]


class SandboxBody(BaseModel):
    action: Literal["setup", "cleanup"]


class RuleBody(BaseModel):
    resource: dict[str, Any]
    lifetime: Literal["session", "project", "user"] = "project"
    expected_version: str


class FactBody(BaseModel):
    content: str
    kind: str = "reference"
    subject: str = "other"
    space: str = ""
    why: str = ""
    pin: bool = False


class MatterPatchBody(BaseModel):
    title: str | None = None
    progress: str | None = None
    next_step: str | None = None
    status: Literal["open", "done", "put_away"] | None = None
    expected_revision: int | None = None


class FactPatchBody(BaseModel):
    content: str | None = None
    why: str | None = None
    kind: str | None = None
    tier: str | None = None
    shareable: bool | None = None
    expected_revision: int | None = None


class SkillBody(BaseModel):
    scope: Literal["project", "user"] = "project"
    # A new skill comes from these two, an edited one from the whole file.
    description: str = ""
    body: str = ""
    text: str | None = None
    expected_revision: str | None = None
    confirm: bool = False


class WorkspaceClone(BaseModel):
    url: str
    parent: str


class ScheduleBody(BaseModel):
    name: str | None = None
    prompt: str | None = None
    trigger: dict[str, Any] | None = None
    recovery_policy: str | None = None
    max_retries: int | None = None
    retry_delay_seconds: float | None = None
    # What happens when it is due; left out it is a new conversation each time.
    action: Literal["notify", "here", "new"] | None = None
    # The work that does it; empty for Wright as the settings make it.
    work: str | None = Field(default=None, max_length=64)
    confirm: bool = False


def add_workspace_routes(router: APIRouter, manager: RuntimeManager, auth: BootstrapAuth) -> None:
    def require(request: Request) -> None:
        if not auth.valid(request.cookies.get(auth.cookie_name)):
            raise HTTPException(status_code=401, detail="authentication required")

    @router.get("/commands")
    def commands(request: Request) -> list[dict[str, str]]:
        require(request)
        # In the interface language, as the terminals say it.
        described = {command.name: command.description for command in session_commands()}
        return [
            {"name": command.name, "description": described.get(command.name, command.description), "usage": command.usage}
            for command in SLASH_COMMANDS.values()
            if command.handler is not None or command.name == "/goal"  # the others without one belong to a terminal
        ]

    @router.get("/workspaces")
    def workspaces(request: Request) -> dict[str, Any]:
        require(request)
        return manager.workspaces()

    @router.get("/folders")
    def folders(request: Request, path: str | None = None) -> dict[str, Any]:
        require(request)
        try:
            return browse_folders(path)
        except FolderBrowseError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/workspaces")
    def register_workspace(body: WorkspaceCreate, request: Request) -> dict[str, Any]:
        require(request)
        try:
            return manager.register_workspace(body.path)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 400, detail=error_detail(exc)) from exc

    @router.post("/workspaces/chat")
    def register_chat(request: Request) -> dict[str, Any]:
        require(request)
        return manager.register_chat()

    @router.post("/workspaces/clone")
    def clone_workspace(body: WorkspaceClone, request: Request) -> dict[str, Any]:
        require(request)
        try:
            return manager.register_workspace(str(clone_repository(body.url, Path(body.parent))))
        except (CloneError, RuntimeManagerError) as exc:
            raise HTTPException(status_code=400, detail=error_detail(exc)) from exc

    @router.post("/workspaces/select")
    def select_workspace(body: WorkspaceSelect, request: Request) -> dict[str, Any]:
        require(request)
        try:
            return manager.select_workspace(body.project_id)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.delete("/workspaces/{registered_id}")
    def unregister_workspace(registered_id: str, request: Request) -> dict[str, Any]:
        require(request)
        try:
            return manager.unregister_workspace(registered_id)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.get("/workspaces/{registered_id}/sessions")
    def workspace_sessions(registered_id: str, request: Request) -> list[dict[str, Any]]:
        require(request)
        try:
            return manager.workspace_sessions(registered_id)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.post("/workspaces/{registered_id}/sessions")
    async def workspace_create_session(registered_id: str, request: Request) -> dict[str, Any]:
        require(request)
        payload: dict[str, Any] = {}
        if request.headers.get("content-type", "").startswith("application/json"):
            raw = await request.json()
            if isinstance(raw, dict):
                payload = raw
        body = WorkspaceSessionBody.model_validate(payload)
        try:
            handle = manager.create_in_workspace(
                registered_id,
                environment=body.environment,
                branch=body.branch,
                model=body.model,
                work=body.work,
                prompt=body.prompt,
                resume=body.resume,
                continue_latest=body.continue_latest,
                client_request_id=body.client_request_id,
                command_id=body.command_id,
                references=body.references,
                attachment_ids=body.attachment_ids,
                document_ids=body.document_ids,
                interaction_mode=body.interaction_mode,
                permission_mode=body.permission_mode,
                execution_mode=body.execution_mode,
                trial=body.trial,
            )
            snapshot = handle.snapshot()
            if getattr(handle, "submit_error", None):
                snapshot["submit_error"] = handle.submit_error
            return snapshot
        except (RuntimeManagerError, WorkspaceCatalogError) as exc:
            status = getattr(exc, "status_code", None) or 409
            raise HTTPException(status_code=status, detail=error_detail(exc)) from exc

    @router.get("/workspaces/{registered_id}/tree")
    def workspace_tree(registered_id: str, request: Request, path: str = "") -> dict[str, Any]:
        require(request)
        root = resolve_project_root(manager, registered_id)
        return _files(root, path, listing=True)

    @router.get("/workspaces/{registered_id}/file")
    def workspace_file(registered_id: str, request: Request, path: str) -> dict[str, Any]:
        require(request)
        return _files(resolve_project_root(manager, registered_id), path, listing=False)

    @router.get("/workspaces/{registered_id}/changes")
    def workspace_changes(
        registered_id: str,
        request: Request,
        scope: Literal["working", "unstaged", "staged"] = "working",
    ) -> dict[str, Any]:
        # Read-only git status of the project checkout, so a history session can
        # mark changed files without starting its runtime. Actions stay per session.
        require(request)
        root = resolve_project_root(manager, registered_id)
        try:
            return list_changes(ProjectContext.local(root), scope)
        except DiffError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Read by the page header after turns, commits and focus, for the directory in view.
    @router.get("/workspaces/{registered_id}/git")
    def workspace_git(registered_id: str, request: Request) -> dict[str, Any]:
        require(request)
        # The launch project counts even when it was never added to the project list.
        launched = registered_id == project_id(manager.project_root)
        return summarize_git(manager.project_root if launched else resolve_project_root(manager, registered_id))

    @router.get("/workspaces/{registered_id}/branches")
    def workspace_branches(registered_id: str, request: Request) -> dict[str, Any]:
        require(request)
        try:
            return {"branches": manager.branches(registered_id)}
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.post("/workspaces/{registered_id}/branch")
    def switch_branch(registered_id: str, body: SwitchBranchRequest, request: Request) -> dict[str, Any]:
        """Give the project checkout another branch, or a new one, with what is not committed there."""
        require(request)
        try:
            return {"branch": manager.switch_branch(registered_id, body.branch, create=body.create)}
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.get("/sessions/{session_id}/git")
    def session_git(session_id: str, request: Request, project_id: str | None = None) -> dict[str, Any]:
        require(request)
        root, _owner = _read_root(manager, session_id, project_id)
        return summarize_git(root)

    @router.get("/workspaces/{registered_id}/references")
    def workspace_references(registered_id: str, request: Request, q: str = "") -> dict[str, Any]:
        require(request)
        try:
            return {"results": manager._directory_for(registered_id).search_references(q)}
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.get("/workspaces/{registered_id}/search")
    def workspace_search(
        registered_id: str, request: Request, q: str = "", kind: str = "file",
    ) -> dict[str, Any]:
        require(request)
        root = resolve_project_root(manager, registered_id)
        sessions = manager.workspace_sessions(registered_id)
        return {"kind": kind, "results": _search(root, sessions, q, kind)}

    @router.get("/workspaces/{registered_id}/schedules")
    def project_schedules(registered_id: str, request: Request) -> list[dict[str, Any]]:
        require(request)
        root = resolve_project_root(manager, registered_id)
        move_old_reminders(root, project_id(root))
        return list_project_schedules(open_autonomy_store, root)

    @router.post("/workspaces/{registered_id}/schedules")
    def new_project_schedule(registered_id: str, body: ScheduleBody, request: Request) -> dict[str, Any]:
        require(request)
        root = resolve_project_root(manager, registered_id)
        if not body.name or not body.prompt or not body.trigger:
            raise HTTPException(status_code=400, detail="name, prompt, and trigger are required")
        try:
            created = create_schedule(open_autonomy_store, root, **body.model_dump(exclude={"confirm", "action"}), action=body.action or "new")
        except ScheduleApiError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        manager.run_schedules(registered_id)
        return created

    @router.get("/workspaces/{registered_id}/schedules/{schedule_id}/runs")
    def project_schedule_runs(registered_id: str, schedule_id: str, request: Request) -> list[dict[str, Any]]:
        require(request)
        root = resolve_project_root(manager, registered_id)
        try:
            runs = list_runs(open_autonomy_store, root, schedule_id)
        except ScheduleApiError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return [{
            **run, "openable": manager.can_open_run(registered_id, str(run["id"])), "question": question_of(root, run),
        } for run in runs]

    @router.get("/workspaces/{registered_id}/works/recent")
    def works_recent(registered_id: str, request: Request) -> dict[str, Any]:
        """What the works did lately, besides the conversations that are listed anyway."""
        require(request)
        try:
            return recent_of_works(resolve_project_root(manager, registered_id))
        except ScheduleApiError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/workspaces/{registered_id}/runs/{run_id}")
    def scheduled_run(registered_id: str, run_id: str, request: Request) -> dict[str, Any]:
        """The schedule of a run, with its other runs."""
        require(request)
        try:
            return runs_beside(resolve_project_root(manager, registered_id), run_id)
        except ScheduleApiError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/workspaces/{registered_id}/runs/{run_id}/seen")
    def see_scheduled_run(registered_id: str, run_id: str, request: Request) -> dict[str, Any]:
        """Someone knows how it went, so it is not pointed out any more."""
        require(request)
        try:
            see_run(resolve_project_root(manager, registered_id), run_id)
        except ScheduleApiError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"seen": True}

    @router.get("/workspaces/{registered_id}/runs/{run_id}/refused")
    def refused_in_run(registered_id: str, run_id: str, request: Request) -> dict[str, Any]:
        """What a run was not allowed to do, and which of it a person can allow for the project."""
        require(request)
        try:
            return refusals_of_run(resolve_project_root(manager, registered_id), run_id)
        except ScheduleApiError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PermissionDefaultsError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/workspaces/{registered_id}/runs/{run_id}/refused/{item_id}/allow")
    def allow_refused_in_run(registered_id: str, run_id: str, item_id: str, request: Request) -> dict[str, Any]:
        require(request)
        try:
            return allow_refused(resolve_project_root(manager, registered_id), run_id, item_id)
        except ScheduleApiError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PermissionDefaultsError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/workspaces/{registered_id}/schedules/{schedule_id}/{action}")
    def project_schedule_action(
        registered_id: str,
        schedule_id: str,
        action: str,
        body: ScheduleBody,
        request: Request,
    ) -> dict[str, Any]:
        require(request)
        root = resolve_project_root(manager, registered_id)
        try:
            changed = project_action(
                open_autonomy_store, root, schedule_id, action, new_action=body.action, **body.model_dump(exclude={"action"}),
            )
        except ScheduleApiError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if action in {"resume", "run"}:
            manager.run_schedules(registered_id)
        return changed

    @router.get("/sessions/{session_id}/workspace")
    def session_workspace(session_id: str, request: Request) -> dict[str, Any]:
        require(request)
        handle = _handle(manager, session_id)
        root = Path(handle.runtime.session_state.workspace_dir)
        project = Path(handle.runtime.session_state.project_root or root)
        return {
            "session_id": session_id,
            "project_id": project_id(project),
            "project_root": str(project),
            "execution_root": str(root),
            "environment": handle.runtime.session_state.environment,
            "execution_mode": handle.runtime.session_state.execution_mode,
            "base_commit": handle.runtime.session_state.base_commit,
            "base_branch": handle.runtime.session_state.base_branch,
            "branch_name": handle.runtime.session_state.branch_name,
            **summarize_git(root),
        }

    @router.get("/sessions/{session_id}/tree")
    def session_tree(
        session_id: str, request: Request, path: str = "", project_id: str | None = None,
    ) -> dict[str, Any]:
        require(request)
        root, _owner = _read_root(manager, session_id, project_id)
        return _files(root, path, listing=True)

    @router.get("/sessions/{session_id}/file")
    def session_file(
        session_id: str, request: Request, path: str, project_id: str | None = None, known: str = "",
    ) -> dict[str, Any]:
        require(request)
        root, _owner = _read_root(manager, session_id, project_id)
        return _files(root, path, listing=False, known=known)

    @router.post("/sessions/{session_id}/file/open")
    def open_session_file(session_id: str, body: OpenFileBody, request: Request) -> dict[str, Any]:
        """Open a file of the project in the person's code editor, on the computer that runs Wright."""
        require(request)
        root, _owner = _read_root(manager, session_id, body.project_id)
        try:
            opened_with = open_in_editor(root, body.path, body.line, editor=body.editor)
        except PathRejected as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileOpenError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"opened": True, "editor": opened_with}

    @router.get("/sessions/{session_id}/picture")
    def session_picture(session_id: str, request: Request, path: str, project_id: str | None = None) -> FileResponse:
        require(request)
        root, _owner = _read_root(manager, session_id, project_id)
        try:
            found, media_type = picture(root, path)
        except PathRejected as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        # The agent may draw it again. A drawing opened by its address must not run what it contains.
        return FileResponse(found, media_type=media_type, headers={
            "Cache-Control": "no-cache",
            "Content-Security-Policy": "default-src 'none'; img-src data:; font-src data:; style-src 'unsafe-inline'; sandbox",
        })

    @router.get("/sessions/{session_id}/search")
    def session_search(
        session_id: str, request: Request, q: str = "", kind: str = "file", project_id: str | None = None,
    ) -> dict[str, Any]:
        require(request)
        root, owner = _read_root(manager, session_id, project_id)
        return {"kind": kind, "results": _search(root, owner.list_sessions(), q, kind)}

    @router.post("/sessions/{session_id}/resolve-files")
    def session_resolve_files(
        session_id: str,
        body: ResolveFilesBody,
        request: Request,
        project_id: str | None = None,
    ) -> dict[str, Any]:
        require(request)
        root, _owner = _read_root(manager, session_id, project_id)
        return {
            "resolved": resolve_file_references(
                root,
                body.candidates[:200],
                context_paths=body.context_paths[:200],
            ),
        }

    @router.post("/sessions/{session_id}/policy")
    def set_policy(session_id: str, body: PolicyBody, request: Request) -> dict[str, Any]:
        require(request)
        try:
            return _handle(manager, session_id).set_execution_policy(
                interaction_mode=body.interaction_mode,
                permission_mode=body.permission_mode,
                execution_mode=body.execution_mode,
            )
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.post("/sessions/{session_id}/plan/start")
    def start_plan(session_id: str, body: StartPlanBody, request: Request) -> dict[str, Any]:
        """Leave Plan mode and carry out the plan written there."""
        require(request)
        try:
            return _handle(manager, session_id).start_plan(body.prompt, body.command_id, body.permission_mode)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.get("/sessions/{session_id}/grants")
    def grants(session_id: str, request: Request) -> dict[str, Any]:
        require(request)
        return run_on_session(_reader(manager, session_id), "grants")

    @router.post("/sessions/{session_id}/grants")
    def create_grant(session_id: str, body: RuleBody, request: Request) -> dict[str, Any]:
        require(request)
        handle = _handle(manager, session_id)
        try:
            return _grant_change(run_on_session(
                handle, "add_grant", body.resource, lifetime=body.lifetime, expected_version=body.expected_version,
            ))
        except SessionServiceError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/sessions/{session_id}/grants/{rule_id}/revoke")
    def revoke_grant(session_id: str, rule_id: str, body: RevokeBody, request: Request) -> dict[str, Any]:
        require(request)
        handle = _handle(manager, session_id)
        try:
            return _grant_change(run_on_session(
                handle, "revoke_grant", rule_id, source=body.source, expected_version=body.expected_version,
            ))
        except SessionServiceError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/sessions/{session_id}/grants/{identity}/{action}")
    def move_grant(
        session_id: str, identity: str, action: Literal["promote", "undo-promotion"],
        body: MoveRuleBody, request: Request,
    ) -> dict[str, Any]:
        require(request)
        handle = _handle(manager, session_id)
        try:
            return _grant_change(run_on_session(
                handle, "move_grant", identity, body.expected_version, undo=action == "undo-promotion",
            ))
        except SessionServiceError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/sessions/{session_id}/sandbox")
    def change_sandbox(session_id: str, body: SandboxBody, request: Request) -> dict[str, Any]:
        require(request)
        try:
            return run_on_session(_handle(manager, session_id), "sandbox", body.action)
        except RuntimeManagerError:
            raise
        except (SessionServiceError, RuntimeError, OSError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/sessions/{session_id}/review")
    def review(
        session_id: str, request: Request, scope: Literal["session", "turn"] = "session", patches: bool = False,
    ) -> dict[str, Any]:
        require(request)
        handle = _reader(manager, session_id)
        try:
            return run_on_session(handle, "turn_changes") if scope == "turn" else run_on_session(handle, "review", patches)
        except (ChangeJournalError, OSError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.get("/sessions/{session_id}/review/patch")
    def review_patch(
        session_id: str, path: str, request: Request, scope: Literal["session", "turn"] = "session",
    ) -> dict[str, Any]:
        require(request)
        try:
            return run_on_session(_reader(manager, session_id), "turn_patch" if scope == "turn" else "review_patch", path)
        except (ChangeJournalError, OSError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/sessions/{session_id}/review/accept")
    def accept_review(session_id: str, body: ReviewBody, request: Request) -> dict[str, Any]:
        require(request)
        return _review_action(manager, session_id, body, "accept")

    @router.post("/sessions/{session_id}/review/revert")
    def revert_review(session_id: str, body: ReviewBody, request: Request) -> dict[str, Any]:
        require(request)
        return _review_action(manager, session_id, body, "revert")

    # Memory and rules belong to the project, not to a session: a history task
    # or a workspace with no tasks can still be inspected and edited.
    memory_holder: dict[str, Any] = {}

    def project_memory_service() -> Any:
        if "service" not in memory_holder:
            memory_holder["service"] = assemble_memory_service()
        return memory_holder["service"]

    def memory_scope(registered_id: str) -> tuple[Any, str]:
        return project_memory_service(), project_id(resolve_project_root(manager, registered_id))

    @router.get("/workspaces/{registered_id}/memory")
    def memory(registered_id: str, request: Request) -> dict[str, Any]:
        require(request)
        service, bound = memory_scope(registered_id)
        try:
            return project_memory(service, bound_project_id=bound)
        except MemoryViewError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/workspaces/{registered_id}/memory/facts")
    def post_fact(registered_id: str, body: FactBody, request: Request) -> dict[str, Any]:
        require(request)
        service, bound = memory_scope(registered_id)
        try:
            return create_fact(
                service, bound_project_id=bound, content=body.content, kind=body.kind,
                subject=body.subject, space=body.space, why=body.why, pin=body.pin,
            )
        except MemoryViewError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.patch("/workspaces/{registered_id}/memory/facts/{fact_id}")
    def patch_fact(registered_id: str, fact_id: str, body: FactPatchBody, request: Request) -> dict[str, Any]:
        require(request)
        service, bound = memory_scope(registered_id)
        try:
            return update_fact(service, fact_id, bound_project_id=bound, fields=body.model_dump(exclude_none=True))
        except MemoryViewError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.patch("/workspaces/{registered_id}/memory/matters/{matter_id}")
    def patch_matter(registered_id: str, matter_id: str, body: MatterPatchBody, request: Request) -> dict[str, Any]:
        require(request)
        service, bound = memory_scope(registered_id)
        try:
            return update_matter(service, matter_id, bound_project_id=bound, fields=body.model_dump(exclude_none=True))
        except MemoryViewError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/workspaces/{registered_id}/memory/facts/{fact_id}/confirm")
    def post_confirm_fact(registered_id: str, fact_id: str, request: Request) -> dict[str, Any]:
        require(request)
        service, bound = memory_scope(registered_id)
        try:
            return confirm_fact(service, fact_id, bound_project_id=bound)
        except MemoryViewError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.delete("/workspaces/{registered_id}/memory/items/{item_id}")
    def remove_memory_item(registered_id: str, item_id: str, body: ConfirmBody, request: Request) -> dict[str, Any]:
        require(request)
        service, bound = memory_scope(registered_id)
        try:
            return forget(service, item_id, bound_project_id=bound, confirm=body.confirm)
        except MemoryViewError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/workspaces/{registered_id}/memory/items/{item_id}/changes")
    def memory_item_changes(registered_id: str, item_id: str, request: Request) -> list[dict[str, Any]]:
        require(request)
        service, bound = memory_scope(registered_id)
        try:
            return item_changes(service, item_id, bound_project_id=bound)
        except MemoryViewError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/workspaces/{registered_id}/memory/changes/{change_id}/revert")
    def post_revert_change(registered_id: str, change_id: int, request: Request) -> dict[str, Any]:
        require(request)
        service, bound = memory_scope(registered_id)
        try:
            return revert_change(service, change_id, bound_project_id=bound)
        except MemoryViewError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/workspaces/{registered_id}/skills")
    def skills(registered_id: str, request: Request) -> dict[str, Any]:
        require(request)
        root = resolve_project_root(manager, registered_id)
        view = list_skills(root, skill_store(), skill_switches(root))
        return {**view, "skills": localized_skills(view["skills"])}

    @router.get("/workspaces/{registered_id}/skills/{skill_id}")
    def skill(registered_id: str, skill_id: str, scope: str, request: Request) -> dict[str, Any]:
        require(request)
        root = resolve_project_root(manager, registered_id)
        try:
            return get_skill(root, skill_store(), skill_switches(root), skill_id, scope)
        except SkillFileError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.put("/workspaces/{registered_id}/skills/{skill_id}")
    def put_skill(registered_id: str, skill_id: str, body: SkillBody, request: Request) -> dict[str, Any]:
        require(request)
        try:
            return save_skill(
                resolve_project_root(manager, registered_id), skill_store(), skill_id, scope=body.scope,
                description=body.description, body=body.body, text=body.text, expected_revision=body.expected_revision,
            )
        except SkillConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except SkillFileError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.delete("/workspaces/{registered_id}/skills/{skill_id}")
    def remove_skill(
        registered_id: str, skill_id: str, body: SkillBody, request: Request,
    ) -> dict[str, Any]:
        require(request)
        try:
            return delete_skill(
                resolve_project_root(manager, registered_id), skill_store(), skill_id,
                scope=body.scope, confirm=body.confirm,
            )
        except SkillFileError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/sessions/{session_id}/documents")
    async def upload_document(
        session_id: str,
        request: Request,
        file: Annotated[UploadFile, File(...)],
    ) -> dict[str, Any]:
        require(request)
        try:
            return await asyncio.to_thread(
                _handle(manager, session_id).upload_document, file.filename or "file", await file.read(),
            )
        except (RuntimeManagerError, DocumentError) as exc:
            status = getattr(exc, "status_code", None) or 400
            raise HTTPException(status_code=status, detail=error_detail(exc)) from exc
        finally:
            await file.close()


def _handle(manager: RuntimeManager, session_id: str):
    try:
        return manager.get(session_id)
    except RuntimeManagerError as exc:
        raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc


def _reader(manager: RuntimeManager, session_id: str):
    """The session to look at, open or only saved."""
    try:
        return manager.reader(session_id)
    except RuntimeManagerError as exc:
        raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc


def _read_root(manager: RuntimeManager, session_id: str, registered_id: str | None):
    """Live or saved session directory; never resumes the session."""
    try:
        return manager.read_root(session_id, registered_id=registered_id)
    except RuntimeManagerError as exc:
        raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc


def resolve_project_root(manager: RuntimeManager, registered_id: str) -> Path:
    try:
        return manager.project_root_for(registered_id)
    except RuntimeManagerError as exc:
        raise HTTPException(status_code=404, detail=error_detail(exc)) from exc


def _files(root: Path, path: str, *, listing: bool, known: str = "") -> dict[str, Any]:
    try:
        if listing:
            return list_directory(root, path)
        return read_text(root, path, known)
    except PathRejected as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _search(root: Path, sessions: list[dict[str, Any]], query: str, kind: str) -> list[dict[str, Any]]:
    if kind == "file":
        return search_files(root, query)
    if kind == "content":
        return search_content(root, query)
    if kind == "symbol":
        return search_symbols(root, query)
    if kind == "task":
        return search_tasks(sessions, query)
    raise HTTPException(status_code=400, detail="kind must be file, content, symbol, or task")


def _review_action(manager: RuntimeManager, session_id: str, body: ReviewBody, action: str) -> dict[str, Any]:
    try:
        return run_on_session(
            _handle(manager, session_id),
            "review_action",
            action,
            body.paths,
            confirm=body.confirm,
            expected_revision=body.expected_revision,
        )
    except SessionServiceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _grant_change(outcome: dict[str, Any]) -> dict[str, Any]:
    if "conflict" in outcome:
        raise HTTPException(status_code=409, detail={"message": outcome["conflict"], "latest": outcome["latest"]})
    return outcome["result"]
