"""Assemble the process-local Wright runtime used by the terminal REPL."""

from __future__ import annotations

import os
import queue
import sys
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from dotenv import dotenv_values, load_dotenv

from wright.application.permission.workflow import AuthorizationWorkflow

from ...common.errors import coded
from ...core.logger import get_logger
from ...core.paths import (
    agent_directories,
    artifact_dir,
    attachment_dir,
    ensure_project_state,
    project_id,
    request_log_dir,
    session_dir,
    skill_directories,
    task_db_path,
    trace_dir,
    wright_home,
)
from ...core.temp_files import session_temp
from ...core.true_paths import resolved
from ...domain.gateway.publisher import PullRequests
from ...domain.model.llm.catalog import ModelRouteError, ModelRouter
from ...domain.model.llm.model_adapters import has_responses_state
from ...domain.model.llm.pricing import PriceBook, PriceError, parse_price_entry
from ...domain.model.llm.providers import ProviderConfigError
from ...domain.model.session import INTERACTIVE_SESSION_LABEL, Session
from ...domain.model.session.errors import CheckpointError
from ...domain.model.session.trial import is_check_session
from ...domain.model.settings import (
    REASONING_EFFORTS,
    LlmSettings,
    SettingsError,
    WrightSettings,
)
from ...domain.model.tool_definition import Tool
from ...domain.model.work import DEFAULT_WORK
from ...domain.model.workspace.project import ProjectContext
from ...domain.policy import (
    PermissionRequest,
    PermissionResponse,
)
from ...domain.policy.verifier import ResultVerifier, Verifier
from ...domain.prompt import SINGLE_RUN_INSTRUCTION, get_role_instruction
from ...infrastructure.browser import (
    MAX_FILE_BYTES,
    FolderPages,
    PlaywrightEngine,
    UserBrowserEngine,
)
from ...infrastructure.config.plugin_list import plugin_list_path
from ...infrastructure.config.secret_store import UserSecretStore
from ...infrastructure.llm.llm import LLMClient
from ...infrastructure.persistence.autonomy_store import AutonomyStore
from ...infrastructure.persistence.directory_turns import FileDirectoryTurns
from ...infrastructure.persistence.request_log import FileRequestLog, prune_request_logs
from ...infrastructure.persistence.session.repository import FileSessionRepository
from ...infrastructure.publishing import GitHubPullRequests
from ...infrastructure.storage.agent_definitions import FileAgentDefinitions
from ...infrastructure.storage.artifacts import ArtifactStore
from ...infrastructure.storage.attachments import (
    AttachmentStore,
    DraftAttachments,
)
from ...infrastructure.storage.plugins import PluginLibrary
from ...infrastructure.storage.project_instructions import ProjectInstructions
from ...infrastructure.storage.saved_results import discard_saved_results
from ...infrastructure.storage.shared_folders import SharedFolders
from ...infrastructure.storage.skill_registry import SkillRegistry
from ...infrastructure.tools.mcp_client import (
    START_WAIT,
    McpManager,
    parse_mcp_servers,
)
from ...infrastructure.tools.result_tool import result_tool
from ..agent import (
    Agent,
    AgentBackgroundRuntime,
    assemble_agent_components,
    bind_root_checkpoint,
    build_agent_tools,
    ensure_system_prompt,
)
from ..browser.browsers import Browsers
from ..browser.session import BrowserSession
from ..browser.user_browser import UserBrowser
from ..execution.directory import DirectoryExecutionCoordinator
from ..execution.services import RuntimeServices
from ..lifecycle import LifecycleConfigError
from ..permission.service import PermissionService
from ..permission.start import StartPermissions
from ..scheduling.reminders import deliver_reminders
from ..session_runtime.events import SessionEvents, session_status
from ..session_runtime.goal_clock import GoalClock
from ..session_runtime.interaction import RoutedPrompter, UserPrompter
from ..session_runtime.live_resources import RuntimeResources
from ..session_runtime.loops import SessionLoops
from ..session_runtime.publisher import EventPublisher
from ..skills import EnabledSkills
from ..tool_execution.approval import InteractiveApprovalHandler
from ..tool_execution.capabilities import assemble_tool_capabilities
from .auto_review import auto_reviewer
from .blocks import chosen_blocks
from .capabilities import local_permission_service
from .host import ApplicationHost
from .images import image_tool
from .knowledge import optional_knowledge_tools
from .lifecycle_loader import hooks_path, load_lifecycle_manager
from .memory_assembly import (
    assemble_memory_manager,
    egress_guard,
)
from .old_reminders import move_old_reminders
from .project_hooks import ProjectHooks
from .project_mcp import ProjectMcp
from .runtime_config import RuntimeConfig
from .session_tools import SessionTools, tools_of
from .settings import (
    command_limits,
    disabled_skills,
    load_settings,
    model_directory,
    monthly_model_budget,
    skill_of_project,
    usage_ledger,
    write_disabled_skills,
)
from .stores import agent_worktrees
from .toolset import has_browser, main_agent_tools, shared_tools
from .work_agents import WorkAgents
from .works import works_store

logger = get_logger(__name__)
# RAGChain's embedder and reranker call SiliconFlow, so its key comes from that provider.
# The only keys a project .env can set; everything else belongs in ~/.wright/
# or ~/.wright/settings.json. Non-secret ones here are legacy aliases of
# project-safe settings (llm.model, llm.context_limit, llm.memory_model).
_PROJECT_ENV_KEYS = frozenset({"OPENAI_API_KEY", "OPENAI_MODEL", "OPENAI_CONTEXT_LIMIT", "WRIGHT_CONTEXT_LIMITS", "OPENAI_MEMORY_MODEL", "TAVILY_API_KEY", "BRAVE_API_KEY"})


@dataclass
class WrightRuntime:
    agent: Agent
    session_state: Session
    event_renderer: SessionEvents
    publisher: EventPublisher
    project_context: ProjectContext
    services: RuntimeServices
    event_queue: queue.Queue[tuple[str, object]]
    agent_idle: threading.Event
    lifecycle: Any
    mcp_manager: McpManager
    project_mcp: ProjectMcp
    project_hooks: ProjectHooks
    checkpoint_store: FileSessionRepository
    autonomy_store: AutonomyStore
    permissions: PermissionService
    assembled_base_tools: list[Tool]
    llm: LLMClient
    resumed: bool
    cancellation_event: threading.Event
    attachment_store: AttachmentStore
    artifact_store: ArtifactStore
    draft_attachments: DraftAttachments
    runtime_resources: RuntimeResources
    sandbox_control: Any = None
    interaction_broker: Any = None
    # Side model that names a session after its first turn; None turns it off.
    title_llm: Any = None
    # Small model that writes the text of a pull request when asked.
    text_llm: Any = None
    # Reads and merges the pull request of the session's branch.
    pull_requests: PullRequests | None = None
    # The skill catalog with the settings switches applied.
    skills: EnabledSkills | None = None
    # The blocks this session is put together from.
    session_tools: SessionTools | None = None
    # Effective settings this runtime was built with.
    settings: WrightSettings = field(default_factory=WrightSettings)
    # Models the picker offers now; asked on each look so settings changes, new keys and sign-ins show up.
    model_choices: Callable[[], tuple[str, ...]] = field(default=tuple)
    # The ApplicationHost owns durable scheduling, SQLite and durable workers.
    # A session catalog may retain it after this Session closes.
    application_host: ApplicationHost | None = None
    directory_coordinator: DirectoryExecutionCoordinator | None = None
    owns_application_host: bool = True
    # Reply text of a turn that ended with the process that ran it, as far as it was seen here.
    unsaved_reply: str = ""
    # Called when a turn has begun and before it reads the conversation.
    before_turn: Callable[[], None] | None = None
    unsubscribe_reminders: Callable[[], None] | None = None
    shutdown_lock: threading.Lock = field(default_factory=threading.Lock)
    shutdown_complete: threading.Event = field(default_factory=threading.Event)


class RuntimeAssemblyError(RuntimeError):
    """A runtime could not be opened; CLI exits, Web returns the message."""

    kind = "config"


class ModelNotChosenError(RuntimeAssemblyError):
    """Nothing says which model to use, as on a new installation."""

    kind = "no_model"


def _make_interaction_handler(prompter: UserPrompter):
    """Adapt ask_user to the dedicated interaction protocol."""

    def handler(request: PermissionRequest) -> PermissionResponse:
        arguments = request.arguments
        answer = prompter.prompt_user(
            question=arguments["question"].strip(),
            context=arguments.get("context", "").strip(),
            options=tuple(arguments.get("options") or ()),
        )
        if answer is None:
            return PermissionResponse("deny")
        return PermissionResponse(
            "allow_once", updated_arguments={**arguments, "answer": answer}
        )

    return handler


class _OpenedRuntime:
    """Resources acquired while assembling one runtime.

    ``abort`` releases whatever has been recorded, in the same order as a
    failed build used to, and a second call does nothing. A host passed in
    by the caller is not closed; only a host this build created is.
    """

    def __init__(self, passed_host: ApplicationHost | None) -> None:
        self.passed_host = passed_host
        self.cancellation_event = threading.Event()
        self.session_state: Session | None = None
        self.runtime_resources: RuntimeResources | None = None
        self.interaction_broker: Any = None
        self.loop_registry: SessionLoops | None = None
        self.background_runtime: AgentBackgroundRuntime | None = None
        self.autonomy_store: AutonomyStore | None = None
        self.created_host: ApplicationHost | None = None
        self.mcp_manager: McpManager | None = None
        self.lifecycle: Any = None
        self.publisher: EventPublisher | None = None
        self.owns_publisher = False
        self._aborted = False

    def abort(self) -> None:
        if self._aborted:
            return
        self._aborted = True
        self.cancellation_event.set()
        if self.lifecycle is not None:
            self.lifecycle.close()
        session_state = self.session_state
        resources = self.runtime_resources
        if resources is not None and session_state is not None:
            cancelled_tasks = resources.close()
            session_state.mark_commands_cancel_requested(
                cancelled_tasks, "runtime assembly failed"
            )
        broker = self.interaction_broker
        if broker is not None:
            broker.close()
        try:
            if self.loop_registry is not None:
                self.loop_registry.close()
        finally:
            try:
                if self.created_host is not None:
                    self.created_host.close()
            finally:
                try:
                    if self.background_runtime is not None and session_state is not None:
                        self.background_runtime.shutdown(session_state.control_plane)
                finally:
                    try:
                        if self.passed_host is None and self.autonomy_store is not None:
                            self.autonomy_store.close()
                    finally:
                        if self.mcp_manager is not None:
                            self.mcp_manager.shutdown()
                        if self.owns_publisher and self.publisher is not None:
                            self.publisher.close()


def _open_session(
    *,
    config: RuntimeConfig,
    checkpoint_store: FileSessionRepository,
    workspace_dir: Path,
    project_root: Path,
    project_context: ProjectContext,
    session_id: str | None,
    resume_chooser: Callable[[list[dict]], str] | None,
    default_execution: str = "sandbox",
) -> tuple[Session, bool]:
    """Create a session or restore one. Raises CheckpointError."""
    resume_arg = config.resume
    if resume_arg is not None:
        resume_id = resume_arg.strip()
        if not resume_id:
            recent = checkpoint_store.list_recent_sessions(limit=5)
            if resume_chooser is None:
                raise CheckpointError("Resuming a session requires an explicit session_id")
            resume_id = resume_chooser(recent)
        return checkpoint_store.load(resume_id), True
    if config.continue_latest:
        return checkpoint_store.load_latest(), True
    return Session.create(
        initial_goal=INTERACTIVE_SESSION_LABEL,
        workspace_dir=workspace_dir,
        session_id=session_id,
        project_root=project_root,
        environment=project_context.environment,
        execution_mode=config.execution_mode or default_execution,
        base_commit=project_context.base_commit,
        base_branch=project_context.base_branch,
        branch_name=project_context.branch_name,
    ), False


_env_project: Path | None = None
_reported_env: set[tuple[Path, tuple[str, ...]]] = set()


def load_env(project: Path | None = None) -> None:
    """Load trusted configuration, then only credentials from the project Wright was started for.

    An entry point names that project once; without one it is the current folder. Projects
    opened later in the web console do not add theirs, because the environment is shared.

    A project's .env can come from a cloned repository or a sandboxed command,
    so it must not reach permission, trust, path or endpoint settings.
    """
    global _env_project
    _env_project = project or _env_project
    load_dotenv(wright_home() / ".env")
    for key, value in UserSecretStore().in_keychain().items():
        os.environ.setdefault(key, value)
    project_env = (_env_project or Path.cwd()) / ".env"
    if not project_env.is_file():
        return
    values = dotenv_values(project_env)
    # Everything else in the file belongs to the project's own program.
    ignored = tuple(sorted(key for key in values if key.startswith("WRIGHT_") and key not in _PROJECT_ENV_KEYS))
    if ignored and (project_env, ignored) not in _reported_env:
        _reported_env.add((project_env, ignored))
        logger.warning(
            "Ignored settings in %s; move them to %s: %s",
            project_env, wright_home() / ".env", ", ".join(ignored),
        )
    for key in _PROJECT_ENV_KEYS:
        value = values.get(key)
        if value is not None and key not in os.environ:
            os.environ[key] = value


def _restore_permissions(project_root: Path, session_state: Session, start: StartPermissions | None) -> PermissionService:
    permissions = local_permission_service(project_root)
    try:
        permissions.restore(session_state, permissions.backend_factory(session_state.workspace_dir, session_state.get_cwd))
        if session_state.authorization.permission_mode is None:
            permissions.set_modes(session_state, permission_mode=permissions.snapshot(session_state).mode)
    except (OSError, ValueError, TypeError) as exc:
        raise RuntimeAssemblyError(f"Could not restore current permissions: {exc}") from exc
    if start is not None:
        # Last, so that the mode the session keeps is its own.
        start.lay_over(session_state)
    return permissions


def _page_files(permissions: PermissionService, session_state: Session) -> FolderPages:
    """Files for the conversation's browser, read as the ``read`` tool would read them."""
    def read(path: Path) -> bytes:
        backend = permissions.backend_factory(session_state.workspace_dir, session_state.get_cwd)
        return permissions.read_file(session_state, backend, path, max_bytes=MAX_FILE_BYTES)

    return FolderPages(read, lambda: Path(session_state.workspace_dir), session_state.get_cwd)


def _approval_workflow(interactive: bool, user_prompter: Any, events: SessionEvents) -> AuthorizationWorkflow:
    """Approval adapters only collect a structured choice; the resolver owns policy."""
    if not interactive:
        return AuthorizationWorkflow()
    return AuthorizationWorkflow(
        approval_handler=InteractiveApprovalHandler(user_prompter, notify_phase=events.on_tool_phase),
        interaction_handler=_make_interaction_handler(user_prompter),
    )


def _bind_interaction_persistence(
    interaction_target: Any,
    session_state: Session,
    autonomy_store: AutonomyStore,
    publisher_reader: Callable[[], EventPublisher],
) -> None:
    bind_persistence = getattr(interaction_target, "set_persistence", None)
    if callable(bind_persistence):
        interaction_scope = f"session:{session_state.session_id}"

        # Project the committed state, even when two decisions commit concurrently.
        status_lock = threading.RLock()

        def publish_status() -> None:
            try:
                with status_lock:
                    waiting = autonomy_store.has_pending_interactions(interaction_scope)
                    publisher_reader().publish(
                        "session.status_changed",
                        session_status(
                            session_state.session_id, lifecycle="open",
                            execution="waiting_for_input" if waiting else "running",
                            queue_reason="waiting for permission or a reply" if waiting else "",
                        ),
                    )
            except Exception:
                # Delivery cannot undo a committed answer or orphan a new request.
                logger.warning("could not publish interaction status", exc_info=True)

        def record_interaction(request_id, kind, payload) -> None:
            active = session_state.active_run()
            autonomy_store.record_interaction(
                interaction_scope, request_id, kind=str(kind), payload=payload,
                run_id=active.run_id if active is not None else "",
            )
            publish_status()

        def resolve_interaction(request_id, _kind, resolution) -> bool:
            status = str(resolution.get("status") or "resolved")
            if status not in {"approved", "denied", "cancelled", "resolved"}:
                status = "cancelled"
            committed = autonomy_store.resolve_interaction(
                interaction_scope,
                request_id,
                resolution={
                    "status": status,
                    "choice": resolution.get("choice"),
                    "tool_name": resolution.get("tool_name", ""),
                },
                status=status,
            )
            publish_status()
            return committed

        bind_persistence(record_interaction, resolve_interaction)


def _is_interactive(interaction_broker: Any, prompter: UserPrompter | None) -> bool:
    env_interactive = os.getenv("WRIGHT_PERMISSION_INTERACTIVE")
    tty_interactive = (
        env_interactive == "1" if env_interactive is not None else sys.stdin.isatty()
    )
    # Web and TUI pass a broker and collect elsewhere. A CLI prompter still
    # follows the tty, so a piped session does not wait on a hub nobody reads.
    return tty_interactive or (
        interaction_broker is not None and prompter is None
    )


def _fold_watermark(llm: LlmSettings) -> float:
    """Where folding starts: the threshold when folding comes first, never when off or summary-only."""
    if not llm.auto_compact or llm.compact_strategy == "summary":
        return float("inf")
    return int(llm.compact_threshold) / 100


def _summary_watermark(llm: LlmSettings) -> float | None:
    """Where a summary is written on its own: the threshold, or 90% (at least) behind folding."""
    if not llm.auto_compact:
        return None
    threshold = int(llm.compact_threshold) / 100
    return threshold if llm.compact_strategy == "summary" else max(0.9, threshold)


def _open_request_log(
    config: RuntimeConfig, settings: WrightSettings, project_root: Path, session_id: str,
) -> FileRequestLog | None:
    """Each request of this session, kept ``logging.request_days`` days; none when off or not persisted."""
    days = settings.logging.request_days
    if days <= 0 or config.no_session_persistence:
        return None
    directory = request_log_dir(project_root)
    prune_request_logs(directory, days)
    return FileRequestLog(directory / f"{session_id}.jsonl")


def _create_llm_clients(
    config: RuntimeConfig,
    session_state: Session,
    model: str,
    attachment_store: AttachmentStore,
    artifact_store: ArtifactStore,
    *,
    llm: LlmSettings,
    router: ModelRouter,
) -> tuple[LLMClient, LLMClient]:
    # Each provider speaks its own protocol. Only --transport overrides it, and
    # a resumed conversation that holds Responses state must stay on Responses.
    preference = config.transport
    if not preference and has_responses_state(record.message for record in session_state.message_records):
        preference = "responses"
    route = router.route(model)
    llm_client = LLMClient(
        base_url=route.base_url,
        api_key=route.api_key,
        model=route.ref,
        context_limit=route.context_limit,
        transport=preference or "auto",
        attachment_store=attachment_store,
        artifact_store=artifact_store,
        route=route,
    )
    llm_client.router = router.route
    llm_client.transport_preference = preference or "auto"
    session_state.llm_transport = llm_client.transport_name
    llm_client.price_book = _live_price_book(llm)
    # 记忆的召回/提取 side-query 可选用更便宜的模型省钱(对标 memdir 用 Sonnet 选记忆)。
    # 配了 llm.memory_model 就单独建个非流式 client,否则复用主 client。
    def auxiliary(name: str, *, stream: bool = False) -> LLMClient:
        if not name:
            return llm_client
        route = router.route(name)
        client = LLMClient.for_route(route, stream=stream, attachment_store=attachment_store, artifact_store=artifact_store)
        client.router = router.route
        return client

    selector_llm = auxiliary(llm.memory_model)
    fast_llm = auxiliary(llm.fast_model, stream=True) if llm.fast_model else selector_llm
    plan_llm = auxiliary(llm.plan_model, stream=True) if llm.plan_model else None
    compact_llm = auxiliary(llm.compact_model, stream=True) if llm.compact_model else None
    fallback_llm = auxiliary(llm.fallback_model, stream=True) if llm.fallback_model else None
    for client in {llm_client, selector_llm, fast_llm, plan_llm, fallback_llm, compact_llm} - {None}:
        client.price_book = llm_client.price_book
        client.usage_ledger = usage_ledger()
        client.session_id = session_state.session_id
        client.current_work = lambda: (session_state.work or {}).get("id") or DEFAULT_WORK
        client.monthly_budget = monthly_model_budget
        client.max_output_tokens = llm.output_limit
        client.idle_timeout = float(llm.idle_timeout)
        client.reasoning_effort = llm.reasoning_effort
        client.session_attachments = session_state.attachments
    if session_state.reasoning_effort in REASONING_EFFORTS:
        for client in {llm_client, plan_llm, fallback_llm} - {None}:
            client.reasoning_effort = session_state.reasoning_effort
    llm_client.fast_client = fast_llm if llm.fast_model else None
    llm_client.plan_client = plan_llm
    llm_client.compact_client = compact_llm
    llm_client.fallback_client = fallback_llm
    return llm_client, selector_llm


def model_router(llm: LlmSettings) -> ModelRouter:
    """Providers, keys and fetched model lists behind llm settings.

    Raises ModelRouteError when the provider file is unusable: guessing
    without it could send a model to the wrong provider.
    """
    directory = model_directory()
    try:
        router = directory.router(llm)
    except ProviderConfigError as exc:
        raise ModelRouteError(f"Could not load model providers: {exc}") from exc
    directory.refresh_stale_in_background(llm)
    return router


def model_choices(llm: LlmSettings) -> tuple[str, ...]:
    """Models every picker offers, the same list Settings assigns roles from."""
    load_env()
    directory = model_directory()
    directory.refresh_stale_in_background(llm)
    return directory.choices(llm)


def live_model_choices(project_root: Path, started_with: LlmSettings) -> tuple[str, ...]:
    """``model_choices`` for the settings as they are now, not as the session started.

    A settings file that cannot be read keeps the settings the session started with.
    """
    try:
        llm = load_settings(project_root).llm
    except SettingsError:
        llm = started_with
    return model_choices(llm)


def _live_price_book(llm: LlmSettings) -> PriceBook:
    """Live provider & public metadata prices plus llm.prices overrides, falling back offline."""
    # Log any malformed llm.prices entries using the same check as _price_book.
    for entry in llm.prices:
        try:
            parse_price_entry(entry)
        except PriceError as exc:
            logger.warning("Ignored llm.prices entry: %s", exc)
    return model_directory().price_book(llm)


def _price_book(entries: Sequence[str]) -> PriceBook:
    """Built-in list prices plus llm.prices; a malformed entry is skipped, not fatal."""
    overrides = {}
    for entry in entries:
        try:
            name, price = parse_price_entry(entry)
        except PriceError as exc:
            logger.warning("Ignored llm.prices entry: %s", exc)
            continue
        overrides[name] = price
    return PriceBook(overrides)


def _open_autonomy_store(
    project_root: Path,
    workspace_dir: Path,
    session_id: str,
    application_host: ApplicationHost | None,
) -> AutonomyStore:
    autonomy_store = AutonomyStore(
        task_db_path(project_root),
        session_id=session_id,
        workspace_dir=workspace_dir,
    )
    # A resumed Web session can rebind its pre-existing application owner.
    # Its durable store is the durable fact source; do not create a competing
    # scheduler/owner merely to reconstruct a conversation runtime.
    if application_host is not None:
        try:
            scheduler = application_host.scheduler_for(autonomy_store)
            autonomy_store = application_host.retained_store(scheduler.session_id)
        except Exception:
            autonomy_store.close()
            raise
    return autonomy_store


def assemble_runtime(
    config: RuntimeConfig,
    *,
    project_context: ProjectContext | None = None,
    publisher: EventPublisher | None = None,
    interaction_broker: Any = None,
    prompter: UserPrompter | None = None,
    session_id: str | None = None,
    start_automation: bool = True,
    automation_session_id: str | None = None,
    application_host: ApplicationHost | None = None,
    directory_coordinator: DirectoryExecutionCoordinator | None = None,
    resume_chooser: Callable[[list[dict]], str] | None = None,
    single_run: bool = False,
    result_schema: dict[str, Any] | None = None,
) -> WrightRuntime:
    """Build one session's runtime.

    ``single_run``: Wright answers one prompt and exits. It waits for slow MCP servers,
    while a session a person opened starts and takes their tools up when they arrive,
    and the agent is told that nobody can answer it.
    ``result_schema``: the run has to hand in its result as data of this shape.
    """
    load_env()

    requested_model = config.model

    requested_workspace = resolved(config.workspace or Path.cwd())
    project_context = project_context or ProjectContext.local(requested_workspace)
    workspace_dir = project_context.execution_root
    project_root = project_context.project_root
    if not workspace_dir.is_dir():
        raise coded(
            RuntimeAssemblyError(f"Workspace does not exist: {workspace_dir}"),
            "error.directory_missing", path=workspace_dir,
        )
    try:
        settings = load_settings(project_root)
    except SettingsError as exc:
        raise RuntimeAssemblyError(f"Could not load settings: {exc}") from exc
    configured_model = settings.llm.model
    ensure_project_state(project_root)
    logger.info("workspace=%s", workspace_dir)
    logger.info("state=%s", session_dir(project_root).parent)

    # 多轮对话:session 整段存活,每轮把用户输入 append 进同一条历史；Agent.run 会把
    # user_goal 更新为当前任务，供 Verifier 和 checkpoint 使用。
    checkpoint_store = FileSessionRepository(session_dir(project_root))
    try:
        session_state, resumed = _open_session(
            config=config,
            checkpoint_store=checkpoint_store,
            workspace_dir=workspace_dir,
            project_root=project_root,
            project_context=project_context,
            session_id=session_id,
            resume_chooser=resume_chooser,
            default_execution=settings.sandbox.default_execution,
        )
    except CheckpointError as exc:
        raise RuntimeAssemblyError(f"Could not resume the session: {exc}") from exc

    permissions = _restore_permissions(project_root, session_state, config.start)

    # An explicit --model wins. Otherwise resuming retains the model selected
    # in that session, falling back to llm.model for new/legacy sessions.
    model = requested_model or session_state.model_name or configured_model
    if not model:
        raise coded(
            ModelNotChosenError("No model is set: choose one in Settings > Models, or pass --model"), "error.no_model",
        )
    session_state.model_name = model
    attachment_store = AttachmentStore(attachment_dir(project_root), session_state.session_id)
    artifact_store = ArtifactStore(artifact_dir(project_root))
    try:
        router = model_router(settings.llm)
        llm_client, selector_llm = _create_llm_clients(
            config, session_state, model, attachment_store, artifact_store,
            llm=settings.llm, router=router,
        )
    except ModelRouteError as exc:
        raise RuntimeAssemblyError(str(exc)) from exc
    llm_client.session_attachments = session_state.attachments
    draft_attachments = DraftAttachments(
        attachment_store, session_state.attachments, project=lambda: Path(session_state.workspace_dir),
    )
    runtime_resources = None  # created after the event queue exists

    opened = _OpenedRuntime(application_host)
    opened.session_state = session_state
    opened.interaction_broker = interaction_broker
    opened.owns_publisher = publisher is None
    event_queue: queue.Queue[tuple[str, object]] = queue.Queue()
    cancellation_event = opened.cancellation_event
    # agent_idle：loop 调度与主输入框都等它；忙碌时不画「你的指令」。
    agent_idle = threading.Event()
    agent_idle.set()
    background_runtime = AgentBackgroundRuntime(event_queue)
    autonomy_store = _open_autonomy_store(
        project_root,
        workspace_dir,
        automation_session_id or session_state.session_id,
        application_host,
    )
    move_old_reminders(project_root, project_id(project_root))
    opened.background_runtime = background_runtime
    opened.autonomy_store = autonomy_store
    from ..command.execution import CommandExecution
    from ..execution.identity import bind_identity

    identity = bind_identity(session_state, autonomy_store)
    command_execution = CommandExecution(
        session_state,
        identity,
        notify=lambda command_id: event_queue.put(("TASK_DONE", command_id)),
        limits=command_limits(settings.tools),
    )
    runtime_resources = RuntimeResources(
        session_state.session_id,
        commands=command_execution,
        identity=identity,
        browser=(
            Browsers(
                BrowserSession(
                    PlaywrightEngine, command_execution.served_ports, partial(permissions.host_rule, session_state),
                    files=_page_files(permissions, session_state),
                ),
                UserBrowser(UserBrowserEngine, partial(permissions.site_rule, session_state)),
            )
            if has_browser(config.mode) else None
        ),
    )
    opened.runtime_resources = runtime_resources
    loop_registry = SessionLoops(autonomy_store, event_queue, agent_idle, stop_turn=cancellation_event.set)
    opened.loop_registry = loop_registry
    services = RuntimeServices(
        agent_background=background_runtime,
        durable_store=autonomy_store,
        loop_registry=loop_registry,
        goal_clock=GoalClock(event_queue),
        artifact_store=artifact_store,
        attachment_store=attachment_store,
        read_instructions=ProjectInstructions(),
        agent_worktrees=agent_worktrees(project_root),
    )
    interaction_target = interaction_broker
    if interaction_target is not None:
        # The publisher may be created later in assembly, so read it when a
        # callback fires instead of binding the current value.
        _bind_interaction_persistence(
            interaction_target, session_state, autonomy_store, lambda: publisher
        )
    mcp_manager: McpManager | None = None
    constructed_application_host: ApplicationHost | None = application_host

    def abort_assembly() -> None:
        """Release resources constructed before a runtime became publishable."""
        opened.mcp_manager = mcp_manager
        opened.publisher = publisher
        opened.abort()
    plugins = PluginLibrary()
    chosen_hooks = hooks_path(settings.hooks.config, config.hooks_config)
    # hooks.trust_project is user-only, like mcp.trust_project below.
    project_hooks = ProjectHooks(
        workspace_dir, project_root, trust_all=settings.hooks.trust_project, chosen=chosen_hooks,
    )
    if single_run and project_hooks.status == "unasked":
        # Nobody can answer here.
        logger.warning(
            "This project's hooks (%s) were not approved and do not run. Look at them with wright hooks, "
            "then approve them with wright hooks trust, or set WRIGHT_TRUST_PROJECT_HOOKS=1",
            ", ".join(project_hooks.files),
        )
    try:
        lifecycle = load_lifecycle_manager(
            workspace_dir,
            session_state.session_id,
            config_path=chosen_hooks,
            project=project_hooks,
            trace_dir=trace_dir(project_root),
            plugins=plugins,
            session=session_state,
            permission_mode=lambda: permissions.snapshot(session_state).mode,
            cancelled=cancellation_event.is_set,
        )
        opened.lifecycle = lifecycle
    except LifecycleConfigError as exc:
        abort_assembly()
        raise RuntimeAssemblyError(f"Could not load lifecycle hooks: {exc}") from exc
    lifecycle.emit(
        "session_start",
        {"resumed": resumed, "workspace_dir": str(workspace_dir)},
        root_turn_id=session_state.agent_root_turn_id,
    )

    # A project's servers may start any program, so opening it does not start them.
    # mcp.trust_project is user-only, so a project file cannot trust itself.
    project_mcp = ProjectMcp(
        workspace_dir, project_root, trust_all=config.trust_project_mcp or settings.mcp.trust_project,
    )
    if single_run and (names := project_mcp.unanswered()):
        # Nobody can answer here.
        logger.warning(
            "This project's MCP servers were not approved and do not start: %s. "
            "Approve them with wright mcp trust, or pass --trust-project-mcp",
            ", ".join(names),
        )
    try:
        # Entries that cannot be used are included, so the interfaces list them with what to fix.
        mcp_configs = project_mcp.usable
        supplied = parse_mcp_servers(config.mcp_servers, include_invalid=True)
        names = {server.name for server in supplied}
        # The person's own entry of a name wins over a plugin's, and what the client brings over both.
        servers = [*(server for server in (*mcp_configs, *project_mcp.waiting) if server.name not in names), *supplied]
        names |= {server.name for server in servers}
        of_plugins = parse_mcp_servers(plugins.mcp_servers(), plugin_list_path(), include_invalid=True)
        mcp_manager = McpManager(
            [*(server for server in of_plugins if server.name not in names), *servers],
            artifact_store=artifact_store,
        )
        opened.mcp_manager = project_mcp.manager = mcp_manager
        mcp_tools = mcp_manager.start(wait=None if single_run else START_WAIT)
    except Exception:
        abort_assembly()
        raise

    publisher = publisher or EventPublisher(
        project_id=project_id(project_root),
        session_id=session_state.session_id,
    )
    opened.publisher = publisher
    if interaction_target is not None:
        from ..planning.projection import bind_plan_events

        bind_plan_events(publisher, session_state, interaction_target)
    event_renderer = SessionEvents(
        publisher,
        runtime_resources=runtime_resources,
    )
    lifecycle.on_notice = event_renderer.on_system_notice
    lifecycle.on_wake = lambda: event_queue.put(("HOOK_FEEDBACK", ""))
    user_prompter = RoutedPrompter(interaction_target, fallback=prompter)
    coordinator = directory_coordinator or DirectoryExecutionCoordinator(FileDirectoryTurns())

    from ..permission.checkpoint import SessionCheckpoint
    if not config.no_session_persistence:
        permissions.bind_checkpoint(session_state.session_id, SessionCheckpoint(checkpoint_store, session_state))
    permissions.policy_updated = lambda owner_id, payload: publisher.publish("session.policy_updated", payload)

    permission_workflow = _approval_workflow(
        _is_interactive(interaction_broker, prompter), user_prompter, event_renderer
    )
    permission_workflow.reviewer = auto_reviewer(
        lambda: session_state, llm_client, project_root=project_root, notify=event_renderer.on_system_notice,
    )

    # 给主 Agent 装上"基础工具 + spawn_agent"的分层工具集:depth=0 是主 Agent,
    # 默认只委派叶子子 Agent（max_depth=1）。嵌套 spawn 仍由控制面支持，
    # 无人值守 durable run 会显式打开第二层。
    # knowledge_search 是只读检索：启用后放进 base，让子 Agent 也能查知识库。
    blocks = chosen_blocks(settings, with_knowledge=config.with_rag)
    active_base_tools = shared_tools(
        config.mode, settings, workspace_dir, image_tool(project_root, _live_price_book(settings.llm)),
    )
    # There whatever the settings say: a work can have the block all the same. Nothing is read before the first search.
    knowledge_tools = optional_knowledge_tools(settings.knowledge, project_root, enabled=True, router=router)

    # defer_to_model 只推迟 MCP 工具的 schema 暴露，连接在 McpManager.start() 里已经开始。
    # 连得慢的服务器和之后的工具变化由 SessionTools 在两次模型请求之间补进来。
    # 设置里关掉的工具在这里就去掉，子 Agent 不会拿到主 Agent 没有的工具。
    assembled_base = [
        tool
        for tool in (
            *active_base_tools,
            *SessionTools.deferred(mcp_tools),
            *knowledge_tools,
        )
        if tool.name not in settings.tools.disabled
    ]
    # ask_user、记忆与 load_skill 只给主 Agent:都在 build_agent_tools 之后
    # 【单独追加】，不进 base_tools。子 Agent 不能绕过父 Agent 直接打断人；
    # 它若信息不足，应把缺口作为结果交回父 Agent。子 Agent 也保持无长期记忆、
    # 无 skill 加载器的纯净上下文——委派时把需要的流程写进任务描述。
    store_manager = assemble_memory_manager(
        llm_client,
        selector_llm=selector_llm,
        session_repository=checkpoint_store,
        turn_recall=settings.memory.recall,
        # Asking the same question again is nothing to remember.
        auto_extract=settings.memory.auto_extract and not is_check_session(session_state.session_id),
        embedding_model=settings.memory.embedding_model,
        router=router,
    )
    # Every tool call that can send text off the machine is checked against
    # memory first, for this agent and every subagent sharing these services.
    # Without the memory block the agent has no memory, but the check
    # stays: facts may already be in a resumed transcript.
    services.egress_guard = egress_guard(store_manager)
    memory_manager = store_manager
    shared_folders = SharedFolders(workspace_dir)
    skill_registry = EnabledSkills(
        SkillRegistry(skill_directories(workspace_dir), plugins, shared_folders),
        disabled_skills(project_root, settings.skills.disabled),
        write_disabled_skills(project_root),
        only=lambda: (session_state.work or {}).get("skills") or (),
        of_project=skill_of_project(project_root),
    )
    request_log = _open_request_log(config, settings, project_root, session_state.session_id)
    work_agents = WorkAgents(FileAgentDefinitions(agent_directories(workspace_dir), plugins, shared_folders))
    tools = main_agent_tools(
        build_agent_tools(
            llm_client.fast_client or llm_client,
            assembled_base,
            depth=0,
            max_depth=1,
            permission_workflow=permission_workflow,
            enable_scheduling=True,
            publisher=publisher,
            permission_service=permissions,
            request_log=request_log,
            definitions=work_agents,
        ),
        mode=config.mode, disabled=settings.tools.disabled, browser=runtime_resources.browser, memory=memory_manager,
        skills=skill_registry,
    )
    # Automation is process/application owned, not consumed by this Session's
    # event worker.  The foreground Session keeps its own subagent runtime but
    # all scheduling tools resolve this host scheduler through RuntimeServices.
    # Assign it before tool-capability assembly so the initial view includes it.
    if constructed_application_host is None:
        constructed_application_host = ApplicationHost(
            workspace_dir=workspace_dir,
            project_context=project_context,
            store=autonomy_store,
            llm=llm_client,
            # Host builds its own MCP wrappers and never retains tools bound
            # to the Session-owned manager above.
            base_tools=tools_of([*active_base_tools, *knowledge_tools], blocks),
            every_tool=[*active_base_tools, *knowledge_tools],
            permission_service=permissions,
            mcp_configs=mcp_configs,
            artifact_store=artifact_store,
            directory_coordinator=coordinator,
        )
        opened.created_host = constructed_application_host
    else:
        constructed_application_host.bind_coordinator(coordinator)
    command_execution.attach_directory(coordinator)
    services.job_scheduler = constructed_application_host.scheduler_for(autonomy_store)
    assembly = assemble_tool_capabilities(
        session_state,
        services,
        runtime_resources,
        workspace_dir=workspace_dir,
        expose_scheduling=True,
        permissions=permissions,
    )

    if result_schema is not None:
        tools.append(result_tool(result_schema))
    # The general tools come first in both lists; build_agent_tools starts from assembled_base.
    session_tools = SessionTools(
        mcp_manager, session_state, base=assembled_base, tools=tools,
        slot=sum(tool.name not in settings.tools.disabled for tool in active_base_tools),
        disabled=settings.tools.disabled, blocks=blocks, works=works_store(), agents=work_agents,
        suggests=not single_run, prompter=user_prompter,
    )
    prepared = session_tools.prepared
    role_instruction = get_role_instruction(config.mode)
    reply_language = {"en": "English", "zh-CN": "Simplified Chinese"}.get(settings.session.reply_language)
    if reply_language:
        role_instruction = f"{role_instruction}\nReply to the user in {reply_language} unless they request another language."
    if single_run:
        role_instruction = f"{role_instruction}\n{SINGLE_RUN_INSTRUCTION}"
    project_instructions = services.read_instructions(workspace_dir)
    ensure_system_prompt(
        session_state, prepared, memory_manager if prepared.memory else None,
        role_instruction=role_instruction, project_instructions=project_instructions,
        permissions=assembly.permissions,
    )
    components = assemble_agent_components(
        session_state=session_state,
        events=event_renderer,
        prepared=prepared,
        assembly=assembly,
        context_watermark=_fold_watermark(settings.llm),
        keep_recent_tool_results=3,
        permission_workflow=permission_workflow,
        cancellation_check=cancellation_event.is_set,
        allow_background_tasks=True,
        lifecycle=lifecycle,
        execution_journal=None,
    )
    agent = Agent(
        llm_client,
        session_state,
        event_renderer,
        prepared,
        assembly,
        components=components,
        memory=memory_manager,
        verifier=Verifier() if result_schema is None else ResultVerifier(session_state),
        checkpoint_store=(
            None
            if config.no_session_persistence
            else checkpoint_store
        ),
        lifecycle=lifecycle,
        skills=skill_registry,
        services=services,
        runtime_resources=runtime_resources,
        expose_scheduling=True,
        role_instruction=role_instruction,
        project_instructions=project_instructions,
        read_instructions=services.read_instructions,
        request_log=request_log,
        summary_at=_summary_watermark(settings.llm),
        tool_source=session_tools,
    )
    session_tools.describe_with(agent.render_prompt, lambda: agent.tool_lookup)
    bind_root_checkpoint(agent)

    try:
        if start_automation:
            constructed_application_host.start()
        # A single run answers and exits; nobody waits for what its conversation planned.
        if not single_run:
            loop_registry.start()
    except Exception:
        abort_assembly()
        raise

    from ...infrastructure.runtime.sandbox import LocalSandboxControl

    runtime = WrightRuntime(
        agent=agent,
        session_state=session_state,
        event_renderer=event_renderer,
        publisher=publisher,
        project_context=project_context,
        services=services,
        event_queue=event_queue,
        agent_idle=agent_idle,
        lifecycle=lifecycle,
        mcp_manager=mcp_manager,
        project_mcp=project_mcp,
        project_hooks=project_hooks,
        checkpoint_store=checkpoint_store,
        autonomy_store=autonomy_store,
        permissions=agent.executor.permissions,
        assembled_base_tools=assembled_base,
        llm=llm_client,
        resumed=resumed,
        cancellation_event=cancellation_event,
        attachment_store=attachment_store,
        artifact_store=artifact_store,
        draft_attachments=draft_attachments,
        runtime_resources=runtime_resources,
        interaction_broker=interaction_broker,
        application_host=constructed_application_host,
        directory_coordinator=coordinator,
        sandbox_control=LocalSandboxControl(),
        title_llm=(llm_client.fast_client or selector_llm) if settings.session.auto_title else None,
        text_llm=llm_client.fast_client or selector_llm,
        pull_requests=GitHubPullRequests(),
        skills=skill_registry,
        session_tools=session_tools,
        settings=settings,
        model_choices=lambda: live_model_choices(project_root, settings.llm),
    )
    runtime.unsubscribe_reminders = services.job_scheduler.subscribe_notices(
        lambda: deliver_reminders(autonomy_store, publisher)
    )
    return runtime


def _extract_what_is_left(rt: WrightRuntime) -> None:
    memory = getattr(rt.agent, "memory", None)
    if memory is None or memory.extraction_delay() is None:
        return
    try:
        memory.flush_extraction(rt.session_state, closing=True)
    except Exception as exc:
        logger.info("memory_shutdown_flush failure_type=%s", type(exc).__name__)
    if rt.agent.checkpoint_store is not None:
        rt.agent.checkpoint()  # with the receipts of what was extracted


def _is_kept(rt: WrightRuntime) -> bool:
    """Whether the conversation can be opened again, so that its schedules have somewhere to go on."""
    store = rt.agent.checkpoint_store
    return store is not None and store.exists(rt.session_state.session_id)


def shutdown_runtime(rt: WrightRuntime) -> None:
    # SessionRunner invokes us when its worker actually exits; direct legacy
    # callers are harmless too.  Do not double-close MCP/database resources.
    with rt.shutdown_lock:
        if rt.shutdown_complete.is_set():
            return
        rt.shutdown_complete.set()
    if rt.unsubscribe_reminders is not None:
        rt.unsubscribe_reminders()
        rt.unsubscribe_reminders = None
    rt.cancellation_event.set()
    if rt.lifecycle is not None:
        rt.lifecycle.close()
    if rt.interaction_broker is not None:
        rt.interaction_broker.close()
    cancelled_tasks = rt.runtime_resources.close()
    rt.session_state.mark_commands_cancel_requested(
        cancelled_tasks, "runtime shutdown"
    )
    # A selected-but-never-sent image has no conversational meaning and should
    # not become durable just because the host exits normally.  Referenced
    # images deliberately remain available for checkpoint resume.
    referenced = {
        attachment_id
        for record in rt.session_state.message_records
        for attachment_id in record.message.get("attachments", [])
        if isinstance(attachment_id, str)
    }
    for attachment_id, record in list(rt.session_state.attachments.items()):
        if attachment_id not in referenced:
            rt.attachment_store.remove(record)
            del rt.session_state.attachments[attachment_id]
    if rt.agent.checkpoint_store is not None:
        rt.agent.last_checkpoint_error = None  # the last chance to save: tell again if it fails
        rt.agent.checkpoint()
    if rt.services.loop_registry is not None:
        rt.services.loop_registry.close()
    if rt.autonomy_store is not None and not rt.autonomy_store.closed and not _is_kept(rt):
        rt.autonomy_store.end_conversation(rt.session_state.session_id, "the conversation was not kept")
    if rt.services.goal_clock is not None:
        rt.services.goal_clock.close()
    if rt.services.agent_background is not None:
        rt.services.agent_background.shutdown(rt.session_state.control_plane)
    # 关闭 MCP session / stdio 子进程,避免残留进程。
    rt.mcp_manager.shutdown()
    # Last, because it asks the model: interfaces exit after a few seconds, and by
    # then no command may be left running and nothing of the session unsaved.
    _extract_what_is_left(rt)
    if rt.owns_application_host and rt.application_host is not None:
        rt.application_host.close()
    if rt.agent.checkpoint_store is None and not rt.resumed:
        # The session is not kept, so nobody can ask for these again.
        discard_saved_results(session_temp(rt.session_state.session_id))
    # The durable store is owned by ApplicationHost.  A Web RuntimeManager can
    # deliberately retain that owner after this individual Session closes.
    if rt.application_host is None and rt.services.durable_store is not None:
        rt.services.durable_store.close()
    rt.publisher.close()
