"""REST API routes for Wright Web interface."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ...application.workspace.change_lock import ChangeBusyError
from ...application.workspace.changes import ChangeConflict
from ...core.preferences import load_preferences, save_preference
from ...domain.model.work import WorkError
from ...domain.model.workspace.worktree import WorktreeError
from ..i18n import t
from ..i18n.locale import LOCALE_LABELS, SUPPORTED_LOCALES, get_locale, set_locale
from ..session_operations import run_on_session
from .auth import BootstrapAuth
from .branch_routes import add_branch_routes
from .check_routes import add_check_routes
from .diff import DiffError
from .errors import error_detail
from .runtime_manager import RuntimeManager, RuntimeManagerError
from .settings_routes import add_settings_routes
from .voice_routes import add_voice_routes
from .work_routes import WorkRequest, drafted
from .workspace_routes import add_workspace_routes, resolve_project_root


class BootstrapRequest(BaseModel):
    token: str


class SessionRequest(BaseModel):
    environment: str | None = None
    # What a new worktree starts from; empty for what is checked out.
    branch: str = ""
    model: str | None = None
    # The work it runs as; empty for Wright as the settings make it.
    work: str = ""
    # Blocks put on or taken off before it began, for this session only.
    blocks: list[str] | None = Field(default=None, max_length=100)
    # The presets it can call on; null for those of its own one.
    works: list[str] | None = Field(default=None, max_length=100)
    prompt: str | None = None
    resume: str | None = None
    continue_latest: bool = False
    client_request_id: str | None = None
    command_id: str | None = None
    references: list[dict[str, Any]] = []
    attachment_ids: list[str] = []
    document_ids: list[str] = []
    interaction_mode: str | None = None
    permission_mode: str | None = None
    execution_mode: Literal["sandbox", "host"] | None = None
    # On the workbench: in no list, and gone with the page.
    trial: bool = False


class LabelRequest(BaseModel):
    label: str


class McpTrustRequest(BaseModel):
    approved: bool


class McpServerRequest(BaseModel):
    """An on/off switch: an MCP server or a skill."""

    enabled: bool


class ModelRequest(BaseModel):
    model: str


class EffortRequest(BaseModel):
    effort: str


class SessionBlocksRequest(BaseModel):
    # null follows the settings again.
    blocks: list[str] | None = Field(default=None, max_length=100)
    # The presets it can call on; null leaves them as they are.
    works: list[str] | None = Field(default=None, max_length=100)


class SessionWorkRequest(BaseModel):
    work: str = Field(default="", max_length=64)
    # What is changed on the workbench and not saved, to try it out.
    draft: WorkRequest | None = None


class RewindRequest(BaseModel):
    message_id: str
    command_id: str
    # Omitted: send the original message again.
    prompt: str | None = None
    # From GET .../rewind/files; omitted: leave files as they are.
    files_revision: str | None = None


class MoveRequest(BaseModel):
    environment: Literal["local", "worktree"]
    # Whether what is not committed goes along when it leaves the project checkout.
    carry: bool = True


class ForkRequest(BaseModel):
    # Omitted: copy the whole conversation.
    message_id: str | None = None


class TurnRequest(BaseModel):
    execution_mode: Literal["sandbox", "host"] | None = None
    prompt: str = ""
    command_id: str
    attachment_ids: list[str] = []
    document_ids: list[str] = []
    references: list[dict[str, Any]] = []
    quotes: list[dict[str, Any]] = []
    # Nobody typed it: it goes on after a suggested block was put on.
    blocks_added: bool = False


class AgentMessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)


# Kept in step with web/src/app/useRailRows.ts.
RAIL_ROWS = ("tools", "works", "schedules", "memory", "knowledge")
RailRow = Literal["tools", "works", "schedules", "memory", "knowledge"]


class PreferenceRequest(BaseModel):
    interface_language: str | None = None
    theme: Literal["dark", "light", "system"] | None = None
    inspector_open: bool | None = None
    inspector_width: int | None = None
    sidebar_open: bool | None = None
    sidebar_width: int | None = None
    # The pages the sidebar leads to.
    sidebar_rows: list[RailRow] | None = None
    # How folded reasoning sits among tool calls: a quiet aside, or the lead line.
    thought_style: Literal["quiet", "lead"] | None = None
    # A finished turn's work before its answer: folded into one line, or left expanded.
    turn_steps: Literal["fold", "expand"] | None = None


# Kept in step with web/src/components/inspector/inspectorWidth.ts.
INSPECTOR_WIDTH_RANGE = (280, 800)
SIDEBAR_WIDTH_RANGE = (180, 400)

ChangeScope = Literal["working", "unstaged", "staged", "branch"]


class ChangeActionRequest(BaseModel):
    action: Literal["stage", "unstage", "discard", "commit"]
    scope: Literal["working", "unstaged", "staged"] = "working"
    paths: list[str] = []
    expected_revision: str
    hunk: int | None = None
    message: str = ""
    confirm: bool = False


def _require_auth(request: Request, auth: BootstrapAuth) -> None:
    if not auth.valid(request.cookies.get(auth.cookie_name)):
        raise HTTPException(status_code=401, detail="authentication required")


def create_api_router(manager: RuntimeManager, auth: BootstrapAuth) -> APIRouter:
    """Create and return the REST API router for Wright Web services."""
    router = APIRouter(prefix="/api/v1")

    @router.get("/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "service": "wright-web", "version": 1}

    @router.post("/auth/exchange")
    def exchange(body: BootstrapRequest, response: Response) -> dict[str, bool]:
        session_token = auth.exchange(body.token)
        if session_token is None:
            raise HTTPException(status_code=401, detail="invalid bootstrap token")
        auth.remember(response, session_token)
        return {"ok": True}

    @router.get("/preferences")
    def preferences(request: Request) -> dict[str, Any]:
        _require_auth(request, auth)
        return _preference_view()

    @router.put("/preferences")
    def update_preferences(body: PreferenceRequest, request: Request) -> dict[str, Any]:
        _require_auth(request, auth)
        if (
            body.interface_language is None
            and body.theme is None
            and body.inspector_open is None
            and body.inspector_width is None
            and body.sidebar_open is None
            and body.sidebar_width is None
            and body.sidebar_rows is None
            and body.thought_style is None
            and body.turn_steps is None
        ):
            raise HTTPException(status_code=400, detail="at least one preference is required")
        if body.interface_language is not None:
            set_locale(body.interface_language, persist=True)
        if body.theme is not None:
            save_preference("theme", body.theme)
        if body.inspector_open is not None:
            save_preference("inspector_open", body.inspector_open)
        if body.inspector_width is not None:
            if _width_or_none(body.inspector_width, INSPECTOR_WIDTH_RANGE) is None:
                raise HTTPException(status_code=400, detail="inspector_width out of range")
            save_preference("inspector_width", body.inspector_width)
        if body.sidebar_open is not None:
            save_preference("sidebar_open", body.sidebar_open)
        if body.sidebar_width is not None:
            if _width_or_none(body.sidebar_width, SIDEBAR_WIDTH_RANGE) is None:
                raise HTTPException(status_code=400, detail="sidebar_width out of range")
            save_preference("sidebar_width", body.sidebar_width)
        if body.sidebar_rows is not None:
            save_preference("sidebar_rows", body.sidebar_rows)
        if body.thought_style is not None:
            save_preference("thought_style", body.thought_style)
        if body.turn_steps is not None:
            save_preference("turn_steps", body.turn_steps)
        return _preference_view()

    @router.get("/project")
    def project(request: Request) -> dict[str, Any]:
        _require_auth(request, auth)
        try:
            return manager.project()
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.get("/sessions")
    def sessions(request: Request, all_projects: bool = False, archived: bool = False) -> list[dict[str, Any]]:
        _require_auth(request, auth)
        options: dict[str, bool] = {}
        if all_projects:
            options["all_projects"] = True
        if archived:
            options["archived"] = True
        return manager.list_sessions(**options)

    @router.post("/sessions")
    def create_session(body: SessionRequest, request: Request) -> dict[str, Any]:
        _require_auth(request, auth)
        try:
            handle = manager.create(
                environment=body.environment,
                branch=body.branch,
                model=body.model,
                work=body.work,
                blocks=body.blocks,
                works=body.works,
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
        except (RuntimeManagerError, ValueError, WorktreeError) as exc:
            raise HTTPException(status_code=409, detail=error_detail(exc)) from exc

    @router.get("/sessions/{session_id}/preview")
    def preview_session(session_id: str, request: Request, project_id: str | None = None) -> dict[str, Any]:
        """History only. This does not start execution."""
        _require_auth(request, auth)
        try:
            return manager.preview(session_id, registered_id=project_id) if project_id else manager.preview(session_id)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.get("/sessions/{session_id}/agents/{task_id}/timeline")
    def subagent_timeline(
        session_id: str, task_id: str, request: Request, project_id: str | None = None,
    ) -> dict[str, Any]:
        """What one subagent did: live while its session is open, else from the saved session."""
        _require_auth(request, auth)
        try:
            return manager.subagent_timeline(session_id, task_id, registered_id=project_id)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.post("/sessions/{session_id}/agents/{task_id}/cancel")
    def cancel_subagent(session_id: str, task_id: str, request: Request) -> dict[str, Any]:
        """Stop one running subagent; the parent Agent carries on with what it reports."""
        _require_auth(request, auth)
        try:
            return manager.get(session_id).cancel_subagent(task_id)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.post("/sessions/{session_id}/agents/{task_id}/message")
    def message_subagent(session_id: str, task_id: str, body: AgentMessageRequest, request: Request) -> dict[str, Any]:
        """Tell one subagent something directly. One that has ended goes on with what it knows."""
        _require_auth(request, auth)
        try:
            return manager.get(session_id).message_subagent(task_id, body.text)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.post("/sessions/{session_id}/agents/{task_id}/merge")
    def merge_subagent(session_id: str, task_id: str, request: Request) -> dict[str, Any]:
        """Bring the changes of a subagent's own directory into the session's. A conflict changes nothing and is reported."""
        _require_auth(request, auth)
        try:
            return manager.get(session_id).merge_subagent(task_id)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.post("/sessions/{session_id}/background/{task_id}/stop")
    def stop_background(session_id: str, task_id: str, request: Request) -> dict[str, Any]:
        """Stop a command that runs in the background. One that has ended already is no error."""
        _require_auth(request, auth)
        try:
            return manager.get(session_id).stop_background(task_id)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.post("/sessions/{session_id}/goal/{action}")
    def change_goal(session_id: str, action: Literal["pause", "resume", "clear"], request: Request) -> dict[str, Any]:
        """Setting a goal is a message: ``/goal`` and what to reach."""
        _require_auth(request, auth)
        try:
            return manager.get(session_id).change_goal(action)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.get("/references")
    def references(request: Request, q: str = "") -> dict[str, Any]:
        """Project-file candidates. Does not create a session or read file bytes."""
        _require_auth(request, auth)
        return {"results": manager.search_references(q)}

    @router.get("/sessions/{session_id}/snapshot")
    def snapshot(session_id: str, request: Request, transcript: bool = True) -> dict[str, Any]:
        """``transcript=false`` leaves out the conversation, which grows with the session."""
        _require_auth(request, auth)
        try:
            return manager.get(session_id).snapshot(transcript=transcript)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.get("/sessions/{session_id}/context/detail")
    def context_detail(
        session_id: str, request: Request, category: str | None = None, turn: int | None = None,
    ) -> dict[str, Any]:
        """Full items of one Context category or turn; the snapshot lists only the largest."""
        _require_auth(request, auth)
        if (category is None) == (turn is None):
            raise HTTPException(status_code=400, detail="pass exactly one of category or turn")
        try:
            return manager.reader(session_id, files=False).context_detail(category=category, turn=turn)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"no such context entry: {exc.args[0]}") from exc

    @router.get("/sessions/{session_id}/context/request")
    def context_request(session_id: str, request: Request, raw: bool = False) -> dict[str, Any]:
        """Every item of the next request in order; ``raw`` adds the wire JSON."""
        _require_auth(request, auth)
        try:
            return manager.reader(session_id, files=False).context_request(raw=raw)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.get("/sessions/{session_id}/turns/{ordinal}/requests")
    def turn_requests(session_id: str, ordinal: int, request: Request) -> dict[str, Any]:
        """Ids of the model requests logged for the ``ordinal``-th user turn."""
        _require_auth(request, auth)
        try:
            return manager.reader(session_id, files=False).turn_requests(ordinal)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.get("/sessions/{session_id}/requests/{request_id}")
    def recorded_request(session_id: str, request_id: str, request: Request) -> dict[str, Any]:
        """One logged model request whole, as sent, and its reply."""
        _require_auth(request, auth)
        try:
            return manager.reader(session_id, files=False).recorded_request(request_id)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.get("/sessions/{session_id}/commands/{command_id}")
    def command_status(session_id: str, command_id: str, request: Request) -> dict[str, Any]:
        """Query a durably accepted command after a client disconnect."""
        _require_auth(request, auth)
        try:
            return manager.get(session_id).command_status(command_id)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.get("/runs/{run_id}")
    def durable_run_history(run_id: str, request: Request) -> dict[str, Any]:
        """Read persisted automation history after its source Session closes."""
        _require_auth(request, auth)
        try:
            return manager.run_history(run_id)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.post("/sessions/{session_id}/turns")
    def submit_turn(session_id: str, body: TurnRequest, request: Request) -> dict[str, Any]:
        """Submit one turn. Creation does not also submit this command."""
        _require_auth(request, auth)
        try:
            handle = manager.get(session_id)
            if body.execution_mode is not None:
                handle.set_execution_policy(execution_mode=body.execution_mode)
            return handle.submit(
                body.prompt,
                body.command_id,
                body.attachment_ids,
                body.document_ids,
                body.references,
                body.quotes,
                blocks_added=body.blocks_added,
            )
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.get("/sessions/{session_id}/rewind/files")
    def rewind_files(session_id: str, message_id: str, request: Request) -> dict[str, Any]:
        """List the files a rewind to this message could restore."""
        _require_auth(request, auth)
        try:
            return manager.get(session_id).rewind_files(message_id)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.post("/sessions/{session_id}/rewind")
    def rewind_turn(session_id: str, body: RewindRequest, request: Request) -> dict[str, Any]:
        """Forget a turn and everything after it, then send it again."""
        _require_auth(request, auth)
        try:
            return manager.get(session_id).rewind(
                body.message_id, body.command_id, body.prompt, body.files_revision,
            )
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.post("/sessions/{session_id}/fork")
    def fork_session(session_id: str, body: ForkRequest, request: Request) -> dict[str, Any]:
        """Open a new session that starts with this one's history."""
        _require_auth(request, auth)
        try:
            return manager.fork(session_id, body.message_id).snapshot()
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.post("/sessions/{session_id}/move")
    def move_session(session_id: str, body: MoveRequest, request: Request) -> dict[str, Any]:
        """Let it go on in the project checkout or in a worktree of its own."""
        _require_auth(request, auth)
        try:
            return manager.move(session_id, body.environment, carry=body.carry).snapshot()
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.get("/sessions/{session_id}/sides")
    def side_sessions(session_id: str, request: Request) -> dict[str, Any]:
        """The side conversations in which something was asked."""
        _require_auth(request, auth)
        return {"sides": manager.side_sessions(session_id)}

    @router.post("/sessions/{session_id}/sides/{side_id}")
    def open_side(session_id: str, side_id: str, request: Request) -> dict[str, Any]:
        """Open a side conversation, or start it under this id. It is a session of its own from there on."""
        _require_auth(request, auth)
        try:
            return {"session_id": manager.open_side(session_id, side_id).session_id}
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.post("/sessions/{session_id}/sides/{side_id}/leave")
    def leave_side(session_id: str, side_id: str, request: Request) -> dict[str, Any]:
        """Its tab was closed. It goes on with an answer, and is kept unless nothing was asked in it."""
        _require_auth(request, auth)
        try:
            manager.leave_side(session_id, side_id)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc
        return {"left": True}

    @router.delete("/sessions/{session_id}/sides/{side_id}")
    def delete_side(session_id: str, side_id: str, request: Request) -> dict[str, Any]:
        """Forget a side conversation; an answer being written stops."""
        _require_auth(request, auth)
        try:
            manager.delete_side(session_id, side_id)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc
        return {"deleted": True}

    @router.post("/sessions/{session_id}/mcp/{name}")
    def set_mcp_server(session_id: str, name: str, body: McpServerRequest, request: Request) -> dict[str, Any]:
        """Turn one MCP server on or off for this conversation."""
        _require_auth(request, auth)
        try:
            return {"mcp_servers": manager.set_mcp_server(session_id, name, body.enabled)}
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.post("/sessions/{session_id}/mcp/{name}/reconnect")
    def reconnect_mcp_server(session_id: str, name: str, request: Request) -> dict[str, Any]:
        """Connect one MCP server again. The result arrives as ``session.mcp_updated``."""
        _require_auth(request, auth)
        try:
            return {"mcp_servers": manager.reconnect_mcp_server(session_id, name)}
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.post("/sessions/{session_id}/mcp/{name}/trust")
    def trust_mcp_server(session_id: str, name: str, body: McpTrustRequest, request: Request) -> dict[str, Any]:
        """Approve or refuse a server that the repository brings along."""
        _require_auth(request, auth)
        try:
            return {"mcp_servers": manager.trust_mcp_server(session_id, name, body.approved)}
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.post("/sessions/{session_id}/hooks/trust")
    def trust_project_hooks(session_id: str, body: McpTrustRequest, request: Request) -> dict[str, Any]:
        """Approve or refuse the hooks that the repository brings along."""
        _require_auth(request, auth)
        try:
            return {"project_hooks": manager.get(session_id).trust_project_hooks(body.approved)}
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.get("/sessions/{session_id}/skills")
    def session_skills(session_id: str, request: Request) -> dict[str, Any]:
        """Skills on disk and whether each is offered to the model."""
        _require_auth(request, auth)
        try:
            return {"skills": manager.skills(session_id)}
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.post("/sessions/{session_id}/skills/{skill_id}")
    def set_skill(session_id: str, skill_id: str, body: McpServerRequest, request: Request) -> dict[str, Any]:
        """Turn one skill on or off in this project's settings."""
        _require_auth(request, auth)
        try:
            return {"skills": manager.set_skill(session_id, skill_id, body.enabled)}
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.get("/sessions/{session_id}/blocks")
    def session_blocks(session_id: str, request: Request) -> dict[str, Any]:
        """The blocks this conversation is put together from, and what each costs."""
        _require_auth(request, auth)
        try:
            return manager.blocks(session_id)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.put("/sessions/{session_id}/blocks")
    def set_session_blocks(session_id: str, body: SessionBlocksRequest, request: Request) -> dict[str, Any]:
        """Other blocks for this conversation only, from its next turn on."""
        _require_auth(request, auth)
        try:
            return manager.set_blocks(session_id, body.blocks, body.works)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.put("/sessions/{session_id}/work")
    def set_session_work(session_id: str, body: SessionWorkRequest, request: Request) -> dict[str, Any]:
        """Let this conversation go on as another work, from its next turn on."""
        _require_auth(request, auth)
        try:
            return manager.set_work(session_id, drafted(body.work, body.draft) if body.draft else body.work)
        except WorkError as exc:
            raise HTTPException(status_code=400, detail=error_detail(exc)) from exc
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.post("/sessions/{session_id}/effort")
    def set_session_effort(session_id: str, body: EffortRequest, request: Request) -> dict[str, Any]:
        _require_auth(request, auth)
        try:
            return manager.set_effort(session_id, body.effort)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.post("/sessions/{session_id}/model")
    def set_session_model(session_id: str, body: ModelRequest, request: Request) -> dict[str, Any]:
        _require_auth(request, auth)
        try:
            return manager.set_model(session_id, body.model)
        except RuntimeManagerError as exc:
            raise HTTPException(
                status_code=exc.status_code or 409,
                detail=str(exc),
            ) from exc

    @router.post("/sessions/{session_id}/attachments")
    async def upload_attachment(
        session_id: str,
        request: Request,
        file: Annotated[UploadFile, File(...)],
    ) -> dict[str, object]:
        _require_auth(request, auth)
        try:
            return await asyncio.to_thread(
                manager.get(session_id).upload_attachment, file.filename or "image", await file.read(),
            )
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc
        finally:
            await file.close()

    @router.get("/sessions/{session_id}/attachments/{attachment_id}")
    def get_attachment(session_id: str, attachment_id: str, request: Request) -> FileResponse:
        _require_auth(request, auth)
        try:
            file = manager.session_file(session_id, "attachment_file", attachment_id)
            return FileResponse(**file, content_disposition_type="inline")
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.get("/sessions/{session_id}/attachments/{attachment_id}/thumbnail")
    def get_attachment_thumbnail(session_id: str, attachment_id: str, request: Request) -> FileResponse:
        _require_auth(request, auth)
        try:
            return FileResponse(**manager.session_file(session_id, "attachment_thumbnail", attachment_id))
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.get("/sessions/{session_id}/artifacts/{artifact_id}")
    def get_artifact(session_id: str, artifact_id: str, request: Request) -> FileResponse:
        """Authenticated delivery of a registered tool artifact only."""
        _require_auth(request, auth)
        try:
            file = manager.session_file(session_id, "artifact_file", artifact_id)
            return FileResponse(**file, content_disposition_type="inline")
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc

    @router.delete("/sessions/{session_id}/attachments/{attachment_id}")
    def delete_attachment(session_id: str, attachment_id: str, request: Request) -> dict[str, bool]:
        _require_auth(request, auth)
        try:
            manager.get(session_id).remove_attachment(attachment_id)
            return {"ok": True}
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.post("/sessions/{session_id}/close")
    def close_session(session_id: str, request: Request) -> dict[str, Any]:
        _require_auth(request, auth)
        try:
            return manager.close(session_id)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/sessions/{session_id}/label")
    def relabel_session(session_id: str, body: LabelRequest, request: Request, project_id: str | None = None) -> dict[str, Any]:
        _require_auth(request, auth)
        try:
            return manager.relabel(session_id, body.label, registered_id=project_id) if project_id else manager.relabel(session_id, body.label)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc

    @router.post("/sessions/{session_id}/archive")
    def archive_session(session_id: str, request: Request, project_id: str | None = None) -> dict[str, Any]:
        _require_auth(request, auth)
        try:
            result = manager.archive(session_id, registered_id=project_id) if project_id else manager.archive(session_id)
            return {
                "removed": result.removed,
                "retained": result.retained,
                "reason": result.reason,
                "path": str(result.path),
                "branch_name": result.branch_name,
            }
        except (RuntimeManagerError, ValueError, WorktreeError) as exc:
            raise HTTPException(status_code=409, detail=error_detail(exc)) from exc

    @router.post("/sessions/{session_id}/unarchive")
    def unarchive_session(session_id: str, request: Request, project_id: str | None = None) -> dict[str, bool]:
        _require_auth(request, auth)
        try:
            manager.unarchive(session_id, registered_id=project_id) if project_id else manager.unarchive(session_id)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc
        return {"archived": False}

    @router.delete("/sessions/{session_id}")
    def delete_session(session_id: str, request: Request, project_id: str | None = None) -> dict[str, Any]:
        _require_auth(request, auth)
        try:
            result = manager.delete(session_id, registered_id=project_id) if project_id else manager.delete(session_id)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 409, detail=error_detail(exc)) from exc
        except (ValueError, WorktreeError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {
            "deleted": True,
            "worktree_removed": result.removed,
            "reason": result.reason,
            "path": str(result.path),
            "branch_name": result.branch_name,
        }

    @router.get("/sessions/{session_id}/changes")
    def changes(session_id: str, request: Request, scope: ChangeScope = "working", patches: bool = False) -> dict[str, Any]:
        _require_auth(request, auth)
        try:
            return run_on_session(manager.reader(session_id), "changes", scope, patches)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc
        except DiffError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/sessions/{session_id}/changes/actions")
    def change_action(session_id: str, body: ChangeActionRequest, request: Request) -> dict[str, Any]:
        _require_auth(request, auth)
        try:
            return run_on_session(manager.get(session_id), "change_action", **body.model_dump())
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc
        except (ChangeConflict, ChangeBusyError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (DiffError, OSError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/sessions/{session_id}/changes/{path:path}")
    def change(session_id: str, path: str, request: Request, scope: ChangeScope = "working") -> dict[str, Any]:
        _require_auth(request, auth)
        try:
            return run_on_session(manager.reader(session_id), "change_patch", path, scope)
        except RuntimeManagerError as exc:
            raise HTTPException(status_code=exc.status_code or 404, detail=error_detail(exc)) from exc
        except ChangeConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (DiffError, OSError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    add_workspace_routes(router, manager, auth)
    def require(request: Request) -> None:
        _require_auth(request, auth)

    add_branch_routes(router, manager, require)
    add_voice_routes(router, manager, Depends(require))
    add_check_routes(router, Depends(require), manager)

    hooks_option = getattr(getattr(manager, "base_args", None), "hooks_config", None)
    add_settings_routes(
        router, require, lambda registered_id: resolve_project_root(manager, registered_id),
        hooks_option=Path(hooks_option) if hooks_option else None,
        session_hooks=lambda: manager.session_hooks(),
    )
    return router


def _width_or_none(value: Any, bounds: tuple[int, int]) -> int | None:
    # bool is an int subclass; a stored true/false is never a width.
    if not isinstance(value, int) or isinstance(value, bool):
        return None
    return value if bounds[0] <= value <= bounds[1] else None


def _preference_view() -> dict[str, Any]:
    stored = load_preferences()
    theme = stored.get("theme")
    if theme not in {"dark", "light"}:
        theme = "dark"
    inspector = stored.get("inspector_open")
    if not isinstance(inspector, bool):
        inspector = True
    sidebar = stored.get("sidebar_open")
    if not isinstance(sidebar, bool):
        sidebar = True
    rows = stored.get("sidebar_rows")
    thought_style = stored.get("thought_style")
    if thought_style not in {"quiet", "lead"}:
        thought_style = "quiet"
    turn_steps = stored.get("turn_steps")
    if turn_steps not in {"fold", "expand"}:
        turn_steps = "fold"
    return {
        "interface_language": get_locale(),
        # Unsaved choices let the browser pick (language, color scheme).
        "interface_language_saved": stored.get("interface_language") in SUPPORTED_LOCALES,
        "theme_saved": stored.get("theme") in {"dark", "light"},
        "supported": [
            {"id": item, "label": LOCALE_LABELS[item]} for item in SUPPORTED_LOCALES
        ],
        "note": t("web.language_note"),
        "theme": theme,
        "inspector_open": inspector,
        "inspector_width": _width_or_none(stored.get("inspector_width"), INSPECTOR_WIDTH_RANGE),
        "sidebar_open": sidebar,
        "sidebar_width": _width_or_none(stored.get("sidebar_width"), SIDEBAR_WIDTH_RANGE),
        # None until the user chose.
        "sidebar_rows": [row for row in rows if row in RAIL_ROWS] if isinstance(rows, list) else None,
        "thought_style": thought_style,
        "turn_steps": turn_steps,
    }
