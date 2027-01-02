"""Catalog of the sessions this process has open, and their execution hosts.

Every interface opens sessions through this service. It keeps the active
runtime capacity, the shared directory coordinator, and ApplicationHost
instances. HTTP status codes and terminal widgets stay in the adapters.

A session runs in one process at a time. Opening one that another process runs
joins it there; see ``attached`` and ``sharing``.
"""

from __future__ import annotations

import argparse
import json
import logging
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, ClassVar
from uuid import uuid4

from ...common.errors import coded
from ...core.file_lock import FileLockUnavailable
from ...core.json_file import changing_json
from ...core.paths import project_id, session_dir, task_db_path
from ...core.true_paths import resolved
from ...domain.gateway.scheduling import JobNotFoundError
from ...domain.gateway.session_links import (
    LinkError,
    LinkRefused,
    SessionClaim,
    SessionLinks,
    SessionOwnedError,
    SessionOwner,
)
from ...domain.model.llm.model_adapters import process_model_name
from ...domain.model.session import (
    INTERACTIVE_SESSION_LABEL,
    HistoryRewriteError,
    Session,
)
from ...domain.model.session.errors import CheckpointError
from ...domain.model.session.moved import SESSION_MOVED_SOURCE, moved_message
from ...domain.model.session.run import TERMINAL_RUN_STATUSES
from ...domain.model.session.side import (
    is_side_session,
    main_session_id,
)
from ...domain.model.session.trial import is_check_session, is_trial_session
from ...domain.model.settings import SettingsError
from ...domain.model.workspace.project import ProjectContext
from ...domain.model.workspace.worktree import ArchiveResult, WorktreeError
from ..composition.host import ApplicationHost, host_lock
from ..composition.runtime import (
    RuntimeAssemblyError,
    RuntimeConfig,
    WrightRuntime,
    assemble_runtime,
    model_choices,
    shutdown_runtime,
)
from ..composition.saved_session import SavedRuntime, saved_runtime
from ..composition.settings import load_settings, permission_defaults
from ..composition.stores import (
    agent_worktrees,
    copy_session_attachments,
    delete_session_files,
    directory_coordinator,
    open_autonomy_store,
    project_checkpoints,
    project_copies,
    project_session_links,
    project_worktrees,
    run_conversations,
    saved_artifact_path,
    saved_attachment_path,
    worktree_setup,
)
from ..execution.directory import DirectoryExecutionCoordinator, DirectoryWaitCancelled
from ..permission.defaults import PermissionDefaultsError
from ..session_runtime.interaction import DeniedPrompter
from ..session_runtime.publisher import EventPublisher
from ..workspace.documents import copy_documents
from ..workspace.git_status import current_branch
from ..workspace.schedule_api import PROJECT_SOURCE
from ..workspace.timeline import project_subagent_timeline
from .attached import AttachedSession, Link, dial
from .controls import work_named
from .goals import saved_goal_view
from .history_projection import seed_ids
from .opening import (
    OpenIntentError,
    choose_resume_id,
    load_checkpoint,
    resolve_new_environment,
)
from .service import SessionService, SessionServiceError
from .sharing import SessionOperations, SessionSharing, ask_summary
from .side import follow_main, new_side_session
from .wire import unpack, unpack_error

logger = logging.getLogger(__name__)

AssembleRuntime = Callable[..., WrightRuntime]

# How long leaving the process waits for open sessions to finish closing.
SHUTDOWN_WAIT_SECONDS = 5.0
# How long opening waits for an owner that is just starting, or just closing.
_OWNER_SECONDS = 5.0
_OWNER_POLL_SECONDS = 0.05
# A session list must not wait for another process that hangs.
_SUMMARY_SECONDS = 0.5
_SUMMARY_RETRY_SECONDS = 10.0


class SessionDirectoryError(RuntimeError):
    def __init__(self, message: str, *, kind: str = "error") -> None:
        super().__init__(message)
        self.kind = kind


def _listed(session_id: str) -> bool:
    """Whether it stands in the list by itself."""
    return not is_side_session(session_id) and not is_trial_session(session_id)


def _takes_place(session_id: str) -> bool:
    """Side conversations and questions asked again on the workbench are short, and close no other session."""
    return not is_side_session(session_id) and not is_check_session(session_id)


def _already_open(session_id: str) -> SessionDirectoryError:
    return coded(
        SessionDirectoryError("session is already active", kind="conflict"),
        "error.session_open", session_id=session_id,
    )


def _open_elsewhere(session_id: str, owner: SessionOwner | None, code: str = "error.session_elsewhere") -> SessionDirectoryError:
    """Refuse what only the process that runs the session can do."""
    where = f"{owner.interface} (process {owner.pid})" if owner is not None else "unknown"
    return coded(
        SessionDirectoryError(f"session {session_id} is open in another Wright: {where}", kind="conflict"),
        code, session_id=session_id,
        interface=owner.interface if owner is not None else "?", pid=owner.pid if owner is not None else "?",
    )


@dataclass
class OpenSession:
    """One live conversation. The runtime stays behind the session service."""

    runtime: WrightRuntime
    service: SessionService
    execution_root: Path
    # What an interface keeps for operations on this session, wherever they come from.
    handle: Any = None

    # Whether another process runs it. See ``AttachedSession``.
    attached: ClassVar[bool] = False

    @property
    def session_id(self) -> str:
        return self.runtime.session_state.session_id

    @property
    def publisher(self) -> EventPublisher:
        return self.runtime.publisher

    @property
    def interactions(self) -> Any:
        return self.runtime.interaction_broker

    def close(self, *, wait_timeout: float | None = 5) -> bool:
        return self.service.close(wait_timeout=wait_timeout)


class SessionDirectory:
    """Open, resume, close, and archive sessions for one project process."""

    def __init__(
        self,
        project_root: Path,
        *,
        capacity: int = 4,
        base_args: argparse.Namespace | None = None,
        assemble: AssembleRuntime = assemble_runtime,
        coordinator: DirectoryExecutionCoordinator | None = None,
        interface: str = "cli",
        operations: Callable[[], SessionOperations] = SessionOperations,
        links: SessionLinks | None = None,
        answers: bool = True,
        takes_over: bool = True,
    ) -> None:
        """``interface`` names this process to others, which may call ``operations`` on its sessions.

        ``answers`` says whether a person here can answer questions, and
        ``takes_over`` whether it continues a session it joined once the
        process running that one is gone.
        """
        if capacity <= 0:
            raise ValueError("session capacity must be positive")
        self.project_root = resolved(project_root)
        if not self.project_root.is_dir():
            raise coded(
                SessionDirectoryError(f"workspace does not exist: {self.project_root}"),
                "error.directory_missing", path=self.project_root,
            )
        self.capacity = capacity
        self.base_args = base_args or argparse.Namespace()
        self._opened_any = False
        self.coordinator = coordinator or directory_coordinator()
        self.worktrees = project_worktrees(self.project_root)
        self.copies = project_copies(self.project_root)
        # Sessions that moved to a new worktree and were not opened there yet.
        self._unprepared: set[str] = set()
        self.checkpoints = project_checkpoints(self.project_root)
        self._assemble = assemble
        self.interface = interface
        self.links = links or project_session_links(self.project_root)
        self._operations = operations
        self._closing = False
        self._answers = answers
        self._takes_over = takes_over
        self._sharing = SessionSharing(self.links, interface=interface, operations=operations)
        self._summaries: dict[str, float] = {}  # owners that did not answer, and when to ask again
        self._sessions: dict[str, OpenSession | AttachedSession] = {}
        self._hosts: dict[Path, ApplicationHost] = {}
        self._root_locks: dict[Path, threading.Lock] = {}
        self._request_locks: dict[str, threading.Lock] = {}
        self._lock = threading.RLock()

    def _prune_closed_locked(self) -> None:
        """Forget sessions whose worker has already stopped.

        A worker can stop on its own (shutdown, an unexpected failure). Its
        checkpoint is on disk, so the entry must not keep holding a capacity
        slot or block reopening the same session.
        """
        for key, opened in list(self._sessions.items()):
            runner = getattr(getattr(opened, "service", None), "runner", None)
            if getattr(runner, "state", None) == "closed":
                self._sessions.pop(key, None)

    def _running_here_locked(self) -> list[OpenSession | AttachedSession]:
        """The sessions that take up capacity. One that runs elsewhere does not, nor what is short."""
        return [
            opened for key, opened in self._sessions.items() if not opened.attached and _takes_place(key)
        ]

    def _open_sides_locked(self, session_id: str) -> list[str]:
        return [key for key in self._sessions if main_session_id(key) == session_id]

    def _make_room(self) -> None:
        """Close the least recently used idle session when capacity is full."""
        with self._lock:
            self._prune_closed_locked()
            running = self._running_here_locked()
            if len(running) < self.capacity:
                return
            candidates = []
            for opened in running:
                if self._sharing.callers(opened.session_id):
                    continue  # someone uses it from another process
                service = getattr(opened, "service", None)
                evictable = getattr(service, "is_evictable", None)
                sides = [self._sessions[key] for key in self._open_sides_locked(opened.session_id)]
                if callable(evictable) and evictable() and all(
                    side.attached or side.service.is_evictable() for side in sides
                ):
                    candidates.append(opened)
            if not candidates:
                return
            victim = min(candidates, key=lambda item: getattr(item.service, "last_activity", 0.0))
        logger.info("closing idle session %s to make room", victim.session_id)
        self.close(victim.session_id)

    def project(self) -> dict[str, Any]:
        try:
            settings = load_settings(self.project_root)
        except SettingsError as exc:
            raise SessionDirectoryError(f"Could not load settings: {exc}", kind="settings") from exc
        llm = settings.llm
        base_model = process_model_name(getattr(self.base_args, "model", None), llm.model)
        with self._lock:
            self._prune_closed_locked()
            active_count = len(self._running_here_locked())
        return {
            "project_id": project_id(self.project_root),
            "name": self.project_root.name,
            "project_root": str(self.project_root),
            "git": self.worktrees.is_git,
            "capacity": self.capacity,
            "active_count": active_count,
            "default_environment": "local",
            "default_model": base_model,
            "default_execution": getattr(self.base_args, "execution_mode", None) or settings.sandbox.default_execution,
            "default_permission_mode": self._start_mode() or self._default_mode(),
            "models": list(model_choices(llm)),
            # The page asks for the uncommitted count on its own: a slow `git status` must not delay it.
            "branch": current_branch(self.project_root),
        }

    def open(
        self,
        *,
        environment: str | None = None,
        model: str | None = None,
        resume: str | None = None,
        continue_latest: bool = False,
        interaction_broker: Any = None,
        publisher: EventPublisher | None = None,
        workspace: Path | None = None,
        resume_chooser: Callable[[list[dict]], str] | None = None,
        session_id: str | None = None,
        client_request_id: str | None = None,
        branch: str = "",
        fork: bool = False,
        wanted: Callable[[], bool] = lambda: True,
        shown: Callable[[], bool] = lambda: True,
        copy: ProjectContext | None = None,
    ) -> OpenSession | AttachedSession:
        """Open a new local session, an explicit worktree, or a saved checkpoint.

        An empty ``resume`` keeps the caller's choice intent. ``continue_latest``
        loads the newest checkpoint. Neither path changes the saved environment.
        A repeated ``client_request_id`` returns the session already created for it.

        A saved session that another process runs is joined there; ``wanted``
        then says whether anybody here still uses it. With ``fork`` a copy of
        the saved session is opened instead. A new worktree starts from
        ``branch``, or from what is checked out. A new session for a test
        question may work in ``copy``, which ``copies`` made for its id and
        which goes when the session is deleted.
        """

        request_lock = (
            self._request_lock(client_request_id) if client_request_id else nullcontext()
        )
        # Closing its tab or deleting it waits for this, and then finds it open.
        side_lock = self._request_lock(resume) if resume and is_side_session(resume) else nullcontext()
        with request_lock, side_lock:
            if resume and not fork:
                self._continue_run(resume)
            return self._open(
                environment=environment,
                model=model,
                resume=resume,
                continue_latest=continue_latest,
                interaction_broker=interaction_broker,
                publisher=publisher,
                workspace=workspace,
                resume_chooser=resume_chooser,
                session_id=session_id,
                client_request_id=client_request_id,
                branch=branch,
                fork=fork,
                wanted=wanted,
                shown=shown,
                copy=copy,
            )

    def _open(
        self,
        *,
        environment: str | None,
        model: str | None,
        resume: str | None,
        continue_latest: bool,
        interaction_broker: Any,
        publisher: EventPublisher | None,
        workspace: Path | None,
        resume_chooser: Callable[[list[dict]], str] | None,
        session_id: str | None,
        client_request_id: str | None,
        branch: str,
        fork: bool,
        wanted: Callable[[], bool],
        shown: Callable[[], bool],
        copy: ProjectContext | None,
    ) -> OpenSession | AttachedSession:
        if client_request_id:
            reused = self._reuse_request(client_request_id)
            if reused is not None and reused in self._sessions:
                return self.get(reused)
            if reused is not None and resume is None and not continue_latest:
                resume = reused
        try:
            resume_id = choose_resume_id(
                self.checkpoints, resume=resume, continue_latest=continue_latest, resume_chooser=resume_chooser,
            )
        except OpenIntentError as exc:
            raise SessionDirectoryError(str(exc), kind=exc.kind) from exc
        # A saved mode is replaced only in the session that the command line names, which is opened first.
        base = self.base_args
        named = not self._opened_any and bool(getattr(base, "resume", None) is not None or getattr(base, "continue_latest", False))
        self._opened_any = True
        if resume_id is not None and fork:
            resume_id = self.fork(resume_id)
        interactions, publisher = interaction_broker, publisher
        if resume_id is None:
            session_id = session_id or uuid4().hex[:12]
        else:
            session_id = resume_id
            with self._lock:
                self._prune_closed_locked()
                if resume_id in self._sessions:
                    raise _already_open(resume_id)
        found = self._claim_or_join(session_id, new=resume_id is None)
        if isinstance(found, Link):
            if named:
                self._refuse_start_options(found)
            return self._attach(found, publisher, interactions, wanted, shown)
        try:
            opened = self._open_here(
                found, session_id, resuming=resume_id is not None, environment=environment, model=model,
                branch=branch, workspace=workspace, interaction_broker=interactions, publisher=publisher,
                mode=self._start_mode() if named or resume_id is None else None, copy=copy,
            )
        except BaseException:
            found.release()
            raise
        if resume_id is None and (work := str(getattr(base, "work", None) or "")):
            try:
                opened.service.set_work(work_named(opened.service.works()["works"], work))
                if model or getattr(base, "model", None):
                    # Named on its own, so it counts for more than the one the work comes with.
                    opened.service.set_model(model or base.model)
            except (SessionServiceError, ValueError) as exc:
                self.delete(opened.session_id)  # nothing was said in it yet
                code, values = ("error.work_unknown", {"name": work}) if isinstance(exc, ValueError) else ("error.work", {"reason": str(exc)})
                raise coded(SessionDirectoryError(str(exc), kind="config"), code, **values) from exc
        if client_request_id:
            self._remember_request(client_request_id, opened.session_id)
        return opened

    def _default_mode(self) -> str:
        """What a session of the project does that has no mode of its own."""
        try:
            return str(permission_defaults(self.project_root).describe()["mode"])
        except PermissionDefaultsError:
            # A session would stop on the same file; the composer just shows the usual default.
            return "default"

    def _start_mode(self) -> str | None:
        start = getattr(self.base_args, "start_permissions", None)
        return start.own_mode if start is not None else None

    def _refuse_start_options(self, link: Link) -> None:
        """The process that runs a session decides what is allowed in it."""
        start = getattr(self.base_args, "start_permissions", None)
        # A single run names all of its options that cannot be used, not only these.
        if start is None or not start.options or start.for_run_only:
            return
        link.end()
        options = ", ".join(start.options)
        raise coded(
            SessionDirectoryError(f"{options} cannot be used with a session that is running elsewhere", kind="conflict"),
            "error.once_session_running", options=options, session_id=link.owner.session_id,
        )

    def _claim_or_join(self, session_id: str, *, new: bool) -> SessionClaim | Link:
        """Become the owner of a session, or a connection to the process that is."""
        if not new and not self.checkpoints.exists(session_id) and self._owner_elsewhere(session_id) is None:
            # Says that there is no such session, and leaves no lock file behind.
            self._load(session_id)
        deadline = time.monotonic() + _OWNER_SECONDS
        while True:
            try:
                return self.links.claim(session_id)
            except SessionOwnedError:
                pass
            except LinkError as exc:
                raise SessionDirectoryError(str(exc), kind="not_found") from exc
            owner = self.links.owner(session_id)
            if owner is not None:
                try:
                    return self._dial(owner)
                except LinkRefused as exc:
                    raise SessionDirectoryError(str(exc), kind="conflict") from exc
                except LinkError as exc:
                    logger.info("could not join session %s in process %s: %s", session_id, owner.pid, exc)
            if time.monotonic() >= deadline:
                raise _open_elsewhere(session_id, owner, "error.session_unreachable")
            time.sleep(_OWNER_POLL_SECONDS)

    def _owner_elsewhere(self, session_id: str) -> SessionOwner | None:
        """The other process, or other directory of this one, that runs a session."""
        with self._lock:
            opened = self._sessions.get(session_id)
        if opened is not None and not opened.attached:
            return None
        try:
            return self.links.owner(session_id)
        except LinkError:
            return None

    def runs_elsewhere(self, session_id: str) -> bool:
        return self._owner_elsewhere(session_id) is not None

    @contextmanager
    def _while_closed(self, session_id: str) -> Iterator[None]:
        """Keep a session that is not open anywhere from being opened meanwhile."""
        try:
            claim = self.links.claim(session_id)
        except SessionOwnedError as exc:
            raise _open_elsewhere(session_id, self.links.owner(session_id)) from exc
        except LinkError as exc:
            raise SessionDirectoryError(str(exc), kind="not_found") from exc
        try:
            yield
        finally:
            claim.release()

    def _dial(self, owner: SessionOwner) -> Link:
        return dial(self.links, owner, interface=self.interface, answers=self._answers)

    def _load(self, session_id: str) -> Any:
        try:
            return load_checkpoint(self.checkpoints, session_id)
        except OpenIntentError as exc:
            raise SessionDirectoryError(str(exc), kind=exc.kind) from exc

    def _attach(
        self, link: Link, publisher: EventPublisher | None, interactions: Any, wanted: Callable[[], bool],
        shown: Callable[[], bool],
    ) -> AttachedSession:
        session_id = link.owner.session_id
        with self._lock:
            if session_id in self._sessions:
                link.end()
                raise _already_open(session_id)
            publisher = publisher or EventPublisher(project_id=project_id(self.project_root), session_id=session_id)
            opened = self._sessions[session_id] = AttachedSession(
                link, publisher=publisher, interactions=interactions, operations=self._operations,
                find_owner=self._continue, wanted=wanted, shown=shown, saved_sessions=self.checkpoints.list_recent_sessions,
            )
        logger.info("joined session %s in process %s", session_id, link.owner.pid)
        return opened

    def _continue(self, attached: AttachedSession) -> OpenSession | Link | None:
        """One attempt to go on with a session whose owner is gone. None means try again."""
        session_id = attached.session_id
        try:
            claim = self.links.claim(session_id)
        except SessionOwnedError:
            owner = self.links.owner(session_id)
            if owner is None:
                return None
            try:
                return self._dial(owner)
            except LinkRefused:
                raise
            except LinkError:
                return None
        try:
            if not self._takes_over:
                raise coded(
                    SessionDirectoryError(f"the Wright process that ran session {session_id} has stopped"),
                    "error.session_owner_stopped",
                )
            unsaved = attached.take_over()
            opened = self._open_here(
                claim, session_id, resuming=True, environment=None, model=None, workspace=None,
                interaction_broker=attached.interactions, publisher=attached.publisher,
                attached=attached, unsaved_reply=unsaved,
            )
        except BaseException:
            claim.release()
            raise
        logger.info("session %s goes on in this process", session_id)
        return opened

    def _open_here(
        self,
        claim: SessionClaim,
        session_id: str,
        *,
        resuming: bool,
        environment: str | None,
        model: str | None,
        workspace: Path | None,
        interaction_broker: Any,
        publisher: EventPublisher | None,
        attached: AttachedSession | None = None,
        unsaved_reply: str = "",
        mode: str | None = None,
        branch: str = "",
        copy: ProjectContext | None = None,
    ) -> OpenSession:
        """Run a session in this process. The caller has its claim, and releases it if this fails.

        A session that was ``attached`` keeps its place, also beyond the capacity. A side conversation needs none.
        """
        created_worktree = False
        context: ProjectContext | None = None
        needs_place = attached is None and _takes_place(session_id)
        if needs_place:
            self._make_room()
        with self._lock:
            self._prune_closed_locked()
            if needs_place and len(self._running_here_locked()) >= self.capacity:
                raise SessionDirectoryError(
                    f"All {self.capacity} session slots are busy with running work; "
                    "stop or close one before opening another",
                    kind="capacity",
                )
            # Read only now: until the claim, its owner may still have written.
            saved = self._load(session_id) if resuming else None
            if saved is not None:
                saved_project = (saved.project_root or self.project_root).resolve()
                if saved_project != self.project_root:
                    raise SessionDirectoryError("checkpoint belongs to a different project")
                context = ProjectContext(
                    project_root=saved_project,
                    execution_root=Path(saved.workspace_dir),
                    environment=saved.environment,
                    base_commit=saved.base_commit,
                    base_branch=saved.base_branch,
                    branch_name=saved.branch_name,
                )
                if not context.execution_root.is_dir():
                    raise coded(SessionDirectoryError(
                        "execution directory is no longer available; the checkpoint can still be viewed",
                        kind="history_only",
                    ), "error.session_directory_missing", path=context.execution_root)
            else:
                try:
                    selected = resolve_new_environment(
                        environment, git=self.worktrees.is_git,
                    )
                except OpenIntentError as exc:
                    raise SessionDirectoryError(str(exc), kind=exc.kind) from exc
                if workspace is not None:
                    requested = resolved(workspace)
                    if requested != self.project_root:
                        raise SessionDirectoryError(
                            "workspace must be the project root; execution directory is chosen separately",
                        )
                if selected == "worktree":
                    context = self.worktrees.create(session_id, branch)
                    created_worktree = True
                elif copy is not None:
                    context = copy
                else:
                    context = ProjectContext.local(self.project_root)
            root = context.execution_root.resolve()
            if saved is None and not model:
                # Start on the model the project offers as its default (the --model flag), as the composer shows.
                model = (getattr(self.base_args, "model", None) or "").strip() or None
            config = self._runtime_config(
                context=context,
                model=model,
                resume=saved.session_id if saved is not None else None,
            )
        root_lock = self._root_lock(root)
        with root_lock:
            with self._lock:
                retained_host = self._hosts.get(root)
            try:
                runtime = self._assemble(
                    config,
                    project_context=context,
                    publisher=publisher,
                    interaction_broker=interaction_broker,
                    session_id=session_id,
                    application_host=retained_host,
                    directory_coordinator=self.coordinator,
                )
            except RuntimeAssemblyError as exc:
                self._rollback_worktree(created_worktree, context)
                raise SessionDirectoryError(str(exc), kind=exc.kind) from exc
            except BaseException:
                self._rollback_worktree(created_worktree, context)
                raise
            host = runtime.application_host
            if host is None:
                shutdown_runtime(runtime)
                self._rollback_worktree(created_worktree, context)
                raise SessionDirectoryError("runtime did not construct ApplicationHost")
            runtime.owns_application_host = False
            runtime.unsaved_reply = unsaved_reply
            if is_side_session(session_id):
                self._work_beside_main(runtime, root)
            if getattr(interaction_broker, "publisher", runtime.publisher) is None:
                interaction_broker.publisher = runtime.publisher
            try:
                from ..workspace.journal import SessionChangeJournal

                SessionChangeJournal(runtime.session_state).ensure_baseline()
            except Exception:
                logger.exception("change baseline was not captured")

            def shutdown(ending: WrightRuntime) -> None:
                """The session belongs to this process until its last checkpoint is written."""
                try:
                    shutdown_runtime(ending)
                finally:
                    self._sharing.end(session_id)
                    claim.release()

            opened = OpenSession(
                runtime=runtime,
                service=SessionService(runtime, shutdown=shutdown),
                execution_root=root,
            )
            try:
                if mode is not None:
                    opened.service.start_in_mode(mode)
                opened.service.start()
            except BaseException:
                shutdown_runtime(runtime)
                self._rollback_worktree(created_worktree, context)
                if retained_host is None and host.state != "closed":
                    host.close()
                raise
            self._show_saved_history(opened)
            with self._lock:
                self._prune_closed_locked()
                conflict = attached is None and session_id in self._sessions
                over_capacity = needs_place and len(self._running_here_locked()) >= self.capacity
                if not conflict and not over_capacity:
                    if attached is None:
                        self._sessions[session_id] = opened
                    self._hosts[root] = host
            if conflict or over_capacity:
                opened.close(wait_timeout=2)
                self._rollback_worktree(created_worktree, context)
                if retained_host is None and host.state != "closed":
                    host.close()
                if conflict:
                    raise _already_open(session_id)
                raise SessionDirectoryError(
                    f"active session capacity {self.capacity} reached; "
                    "close a session before opening another",
                    kind="capacity",
                )
        if saved is not None:
            # Opening an archived conversation brings it back to the main list.
            try:
                self.checkpoints.set_archived(saved.session_id, False)
            except CheckpointError:
                logger.exception("could not clear the archive mark of %s", saved.session_id)
        self._sharing.share(opened, claim)
        with self._lock:
            unprepared = created_worktree or session_id in self._unprepared
            self._unprepared.discard(session_id)
        if unprepared:
            self._prepare(opened)
        return opened

    def _prepare(self, opened: OpenSession) -> None:
        """Run the project's setup commands before the first message, as if the user typed them there."""
        setup = worktree_setup(self.project_root)
        if setup.status == "approved":
            opened.service.run_user_command(setup.command)
        elif setup.status == "unasked":
            opened.service.unapproved_setup = list(setup.commands)

    def working_sessions(self) -> list[dict[str, str]]:
        """The sessions run here that are not done: a turn, a question, a goal, a loop, or something in the background."""
        with self._lock:
            opened = [(key, value) for key, value in self._sessions.items() if not value.attached]
        return [
            {"project_root": str(self.project_root), "session_id": key} for key, value in opened if value.service.goes_on()
        ]

    def keeps_working(self, seconds: float = 1.0) -> bool:
        """Whether something goes on here, other than a turn that is just ending."""
        until = time.monotonic() + seconds
        while self.working_sessions():
            if time.monotonic() >= until:
                return True
            time.sleep(0.05)
        return False

    def _end_schedules_of(self, session_id: str) -> None:
        """What was to go on in this conversation has nowhere to do so any more."""
        if not task_db_path(self.project_root).exists():
            return
        store = open_autonomy_store(self.project_root, PROJECT_SOURCE)
        try:
            store.end_conversation(session_id, "the conversation was deleted")
        finally:
            store.close()

    def has_schedules(self) -> bool:
        """Whether something of this project is planned that needs a running Wright."""
        return bool(self._scheduled_directories())

    def _scheduled_directories(self) -> list[Path]:
        if not task_db_path(self.project_root).exists():
            return []
        store = open_autonomy_store(self.project_root, PROJECT_SOURCE)
        try:
            return store.directories_with_work()
        finally:
            store.close()

    def run_schedules(self) -> None:
        """Have the schedules of this project run here, also while none of its sessions is open.

        Does nothing for a directory that already has a host, or no work for one.
        """
        for root in self._scheduled_directories():
            if root.is_dir():
                self._host_without_session(root)

    def _host_without_session(self, root: Path) -> None:
        """Assemble a session only for the host that comes with it, as a session that was opened and closed leaves one."""
        with self._root_lock(root):
            with self._lock:
                if self._closing or root in self._hosts:
                    return
            context = ProjectContext(project_root=self.project_root, execution_root=root)
            # Managed worktrees are named after their owning session. Preserve
            # that environment when reviving its schedules without an open UI.
            if root != self.project_root and root == self.worktrees.path_of(root.name) and self.checkpoints.exists(root.name):
                saved = self._saved_context(root.name)
                if saved.execution_root == root and saved.project_root == self.project_root:
                    context = saved
            model = (getattr(self.base_args, "model", None) or "").strip() or None
            config = replace(self._runtime_config(context=context, model=model, resume=None), no_session_persistence=True, start=None)
            runtime = self._assemble(
                config, project_context=context, prompter=DeniedPrompter(), directory_coordinator=self.coordinator,
            )
            runtime.owns_application_host = False
            shutdown_runtime(runtime)
            host = runtime.application_host
            with self._lock:
                if not self._closing:
                    self._hosts[root] = host
                    return
        host.close()

    @staticmethod
    def _show_saved_history(opened: OpenSession) -> None:
        """Let the display of this session start from everything that is on record."""
        if not opened.runtime.resumed:
            return
        opened.service.runner.settled.wait(5)
        ids = seed_ids(opened.runtime.session_state)
        opened.publisher.capture(lambda _seq, _stream: opened.publisher.display.add_history(*ids))

    def _root_lock(self, root: Path) -> threading.Lock:
        with self._lock:
            lock = self._root_locks.get(root)
            if lock is None:
                lock = threading.Lock()
                self._root_locks[root] = lock
            return lock

    def subagent_timeline(self, session_id: str, task_id: str) -> dict[str, Any]:
        """One subagent of a saved session, read from its checkpoint without starting anything."""
        try:
            saved, _saved_at = self._kept_in(session_id).load_with_saved_at(session_id)
        except CheckpointError as exc:
            raise SessionDirectoryError(str(exc), kind="not_found") from exc
        view = project_subagent_timeline(saved, task_id)
        if view is None:
            raise SessionDirectoryError(f"no transcript kept for subagent {task_id}", kind="not_found")
        return view

    def saved_file(self, session_id: str, kind: str, file_id: str) -> dict[str, Any]:
        """An image or a tool's file of a saved session, as ``run_on_session`` gives it for an open one."""
        try:
            saved, _saved_at = self._kept_in(session_id).load_with_saved_at(session_id)
        except CheckpointError as exc:
            raise SessionDirectoryError(str(exc), kind="not_found") from exc
        root = (saved.project_root or self.project_root).resolve()
        try:
            if kind == "artifact_file":
                ref = saved.artifact(file_id)
                if ref is not None:
                    return {"path": str(saved_artifact_path(root, ref)), "media_type": ref.media_type, "filename": ref.name}
            elif (record := saved.attachments.get(file_id)) is not None:
                if kind == "attachment_thumbnail":
                    path = saved_attachment_path(root, session_id, record, thumbnail=True)
                    return {"path": str(path), "media_type": "image/webp"}
                path = saved_attachment_path(root, session_id, record)
                return {"path": str(path), "media_type": record.media_type, "filename": record.filename}
        except (OSError, ValueError) as exc:
            raise SessionDirectoryError(str(exc), kind="not_found") from exc
        raise SessionDirectoryError("no such file in this session", kind="not_found")

    def preview(self, session_id: str) -> dict[str, Any]:
        """Read a checkpoint without starting a runtime or a worktree."""

        main_id = main_session_id(session_id)
        try:
            if main_id and not self.checkpoints.exists(session_id):
                # A side conversation in which nothing was asked yet is not saved.
                saved, saved_at = new_side_session(self.checkpoints.load(main_id), session_id), time.time()
            else:
                saved, saved_at = self._kept_in(session_id).load_with_saved_at(session_id)
        except CheckpointError as exc:
            if session_id.startswith("run_"):
                error = SessionDirectoryError("nothing is kept of this run", kind="not_found")
                raise coded(error, "error.run_not_kept") from exc
            raise SessionDirectoryError(str(exc), kind="not_found") from exc
        saved_project = (saved.project_root or self.project_root).resolve()
        if saved_project != self.project_root:
            raise SessionDirectoryError("checkpoint belongs to a different project")
        from .history_projection import project_history, seed_ids

        turn_ids, run_ids = seed_ids(saved)
        execution_root = Path(saved.workspace_dir)
        from ..workspace.context_usage import calibrate
        from ..workspace.timeline import (
            project_accessed_files,
            project_subagents,
            project_timeline,
        )

        plan = {}
        manager = getattr(saved, "plan_manager", None)
        snapshot = getattr(manager, "snapshot", None)
        if callable(snapshot):
            from ..planning.projection import project_plan

            plan = project_plan(
                snapshot() or {}, [], owner_task_id=saved.agent_task_id or "",
                owner_session_id=saved.session_id, observed_at=saved_at,
            )
        return {
            "view_only": True,
            "history": project_history(saved, turn_ids, run_ids),
            "timeline": project_timeline(saved, [], stopped=True),
            "subagents": project_subagents(saved),
            "accessed_files": project_accessed_files(saved),
            "plan": plan,
            "context_breakdown": calibrate(
                dict(saved.request_context_breakdown), saved.context_history,
            ) if saved.request_context_breakdown else None,
            "session": {
                "session_id": saved.session_id,
                "lifecycle": "closed",
                "execution": "idle",
                "status": "closed",
                "active": False,
                "user_goal": saved.display_title() if hasattr(saved, "display_title") else saved.user_goal,
                "model": saved.model_name,
                "work": (saved.work or {}).get("id", ""),
                "blocks": saved.blocks,
                # What the model takes is in the model list; only the choice is the conversation's own.
                "reasoning_effort": saved.reasoning_effort,
                "interaction_mode": saved.authorization.interaction_mode,
                "permission_mode": saved.authorization.permission_mode
                # Only one that can go on has a use for the mode it would go on with.
                or (self._default_mode() if execution_root.is_dir() else None),
                "environment": saved.environment,
                "execution_mode": saved.execution_mode,
                "execution_root": str(execution_root),
                "project_root": str(saved_project),
                "base_commit": saved.base_commit,
                "base_branch": saved.base_branch,
                "branch_name": saved.branch_name,
                "recoverable": execution_root.is_dir(),
                "goal": saved_goal_view(saved),
            },
        }

    def read_root(self, session_id: str) -> Path:
        """A session's execution directory for read-only file access; see ``_verified_context``."""
        with self._lock:
            opened = self._sessions.get(session_id)
        if opened is not None:
            return Path(opened.runtime.session_state.workspace_dir).resolve()
        return self._verified_context(self._read_saved(session_id)).execution_root

    def saved_session(self, session_id: str, *, files: bool = True) -> SavedRuntime:
        """What can be read of a session that does not run. ``files`` is for what needs its directory."""
        saved = self._read_saved(session_id)
        return saved_runtime(saved, self.project_root, self._verified_context(saved) if files else None)

    def _kept_in(self, session_id: str) -> Any:
        """Where to read a saved session: a scheduled run that nobody continued is kept apart."""
        if not self.checkpoints.exists(session_id):
            kept = run_conversations(self.project_root)
            if kept.exists(session_id):
                return kept
        return self.checkpoints

    def _read_saved(self, session_id: str) -> Session:
        try:
            saved = self._kept_in(session_id).load(session_id)
        except CheckpointError as exc:
            raise SessionDirectoryError(str(exc), kind="not_found") from exc
        if (saved.project_root or self.project_root).resolve() != self.project_root:
            raise SessionDirectoryError("checkpoint belongs to a different project")
        return saved

    def _verified_context(self, saved: Session) -> ProjectContext:
        """Where a saved session works.

        The directory must still be the one Wright would resume into: the
        project root for a local session, or a worktree Wright created for this
        project. Anything else is refused, never replaced with the current checkout.
        """
        saved_project = (saved.project_root or self.project_root).resolve()
        try:
            context = ProjectContext(
                project_root=saved_project,
                execution_root=Path(saved.workspace_dir),
                environment=saved.environment,
                base_commit=saved.base_commit,
                base_branch=saved.base_branch,
                branch_name=saved.branch_name,
            )
            if context.environment == "worktree":
                self.worktrees.validate(context)
            elif context.execution_root != self.project_root:
                raise WorktreeError("execution directory is not this project")
        except (ValueError, WorktreeError) as exc:
            raise SessionDirectoryError(
                f"execution directory cannot be verified: {exc}", kind="history_only",
            ) from exc
        if not context.execution_root.is_dir():
            raise coded(
                SessionDirectoryError("execution directory is no longer available", kind="history_only"),
                "error.session_directory_missing", path=context.execution_root,
            )
        return context

    def fork(self, session_id: str, message_id: str | None = None) -> str:
        """Save a new session holding ``session_id``'s history up to the turn
        that contains ``message_id`` (all of it when omitted); returns its id.

        The fork works in the same checkout. Files are not copied. A session
        that another process is working on is copied up to its last finished turn.
        """
        with self._lock:
            opened = self._sessions.get(session_id)
        elsewhere = self._owner_elsewhere(session_id) is not None
        if opened is not None and not opened.attached:
            if not opened.service.is_evictable():
                raise SessionDirectoryError(
                    "wait until the session is idle before forking it", kind="conflict",
                )
            opened.service.persist()
        try:
            saved = self._kept_in(session_id).load(session_id)
        except CheckpointError as exc:
            raise SessionDirectoryError(str(exc), kind="not_found") from exc
        saved_project = (saved.project_root or self.project_root).resolve()
        if saved_project != self.project_root:
            raise SessionDirectoryError("checkpoint belongs to a different project")
        if saved.environment != "local":
            # Two sessions sharing one worktree would remove it from under
            # each other when either is archived.
            raise coded(
                SessionDirectoryError("only sessions in the project checkout can be forked"),
                "error.fork_worktree", session_id=session_id,
            )
        fork_id = uuid4().hex[:12]
        try:
            end = saved.turn_end_index(message_id) if message_id else len(saved.message_records)
            if elsewhere and saved.current_run_status() not in {*TERMINAL_RUN_STATUSES, "idle"}:
                end = min(end, saved.active_turn_start_message_index)
            forked = saved.detach_as_fork(fork_id, end=end)
        except HistoryRewriteError as exc:
            raise SessionDirectoryError(str(exc)) from exc
        if forked.attachments:
            forked.attachments = copy_session_attachments(
                self.project_root, session_id, fork_id, forked.attachments,
            )
        if forked.documents:
            forked.documents = copy_documents(self.project_root, fork_id, forked.documents)
        # The branch a session brought from its worktree stays with that session.
        forked.branch_name = forked.base_commit = forked.base_branch = None
        self.checkpoints.save(forked)
        return fork_id

    def side_session(self, session_id: str, side_id: str) -> str:
        """Save an empty side conversation under this id unless there is one; open it like any other session."""
        if is_side_session(session_id):
            raise coded(SessionDirectoryError("a side conversation has none of its own"), "error.side_of_side")
        self._require_side(session_id, side_id)
        self._continue_run(session_id)
        with self._request_lock(side_id):
            if not self.checkpoints.exists(side_id):
                opened = self.active(session_id)
                if opened is not None and not opened.attached and not self.checkpoints.exists(session_id):
                    opened.service.persist()  # nothing was said in it yet
                self.checkpoints.save(new_side_session(self._load(session_id), side_id))
        return side_id

    @staticmethod
    def _require_side(session_id: str, side_id: str) -> None:
        if main_session_id(side_id) != session_id:
            raise SessionDirectoryError("not a side conversation of this session", kind="not_found")

    def side_sessions(self, session_id: str) -> list[dict[str, Any]]:
        """Its side conversations in which something was asked, the last used first."""
        listed = []
        for saved in self.checkpoints.list_side_sessions(session_id):
            opened = self.active(saved["session_id"])
            live = {} if opened is None else opened.service.summary()
            execution = live.get("execution", "idle")
            if saved["title"] or execution != "idle":
                title = str(live.get("user_goal") or "")
                listed.append({
                    **saved, "title": saved["title"] if title in {"", INTERACTIVE_SESSION_LABEL} else title,
                    "execution": execution, "pending_interactions": live.get("pending_interactions", 0),
                })
        return listed

    def delete_side(self, session_id: str, side_id: str) -> None:
        """Forget one of its side conversations, if it is there. The directory they share stays as it is."""
        self._require_side(session_id, side_id)
        with self._request_lock(side_id):
            self._delete_side(side_id)

    def _delete_side(self, side_id: str) -> None:
        self._close_side(side_id)
        if self.checkpoints.exists(side_id):
            with self._while_closed(side_id):
                self.checkpoints.delete(side_id)
        delete_session_files(self.project_root, side_id)
        self._end_schedules_of(side_id)

    def leave_side(self, session_id: str, side_id: str) -> None:
        """Nobody looks at it any more: it stops taking up memory, unless it still works. An empty one is forgotten."""
        self._require_side(session_id, side_id)
        with self._request_lock(side_id):
            opened = self.active(side_id)
            if opened is not None and (opened.attached or not opened.service.is_evictable()):
                return
            if any(item["session_id"] == side_id for item in self.side_sessions(session_id)):
                self.close(side_id)
            else:
                self._delete_side(side_id)

    def _side_ids(self, session_id: str) -> list[str]:
        """All of them: saved ones, and those open that were not saved yet."""
        with self._lock:
            opened = self._open_sides_locked(session_id)
        return list(dict.fromkeys([*opened, *self.checkpoints.side_session_ids(session_id)]))

    def _close_side(self, side_id: str) -> None:
        if (owner := self._owner_elsewhere(side_id)) is not None:
            raise _open_elsewhere(side_id, owner)
        self.close(side_id)
        with self._lock:
            if side_id in self._sessions:
                raise SessionDirectoryError("the side conversation is still closing", kind="busy")

    def _work_beside_main(self, runtime: WrightRuntime, root: Path) -> None:
        """Let a side conversation see the main one, share its permissions, and know when its commands may disturb it."""
        side = runtime.session_state
        main_id = main_session_id(side.session_id)
        # Limits of the command line, which every session opened here got.
        for_this_run = next(iter(side.authorization.lineage()[1:]), None)

        def copy_files(main: Session, target: Session) -> None:
            target.attachments = copy_session_attachments(
                self.project_root, main_id, target.session_id, main.attachments,
            )
            target.documents = copy_documents(self.project_root, target.session_id, main.documents)

        def running_main() -> WrightRuntime | None:
            opened = self.active(main_id)
            return None if opened is None or opened.attached else opened.runtime

        def share_permissions(main: Session) -> None:
            here = running_main()
            if here is None and for_this_run is not None:
                main.authorization.bind_parent(for_this_run)
            # What the person allows in either conversation holds in both, and the mode is the main one's.
            side.authorization.bind_parent((main if here is None else here.session_state).authorization)
            if side.execution_mode != main.execution_mode:
                runtime.permissions.set_modes(side, execution_mode=main.execution_mode)

        def before_turn() -> None:
            main, here = self._load(main_id), running_main()
            share_permissions(main)
            working = self.coordinator.occupied(root) if here is None else not here.agent_idle.is_set()
            follow_main(side, main, copy_files, working=working)

        share_permissions(self._load(main_id))
        runtime.before_turn = before_turn
        runtime.agent.tool_dispatcher.works_beside = lambda: self.coordinator.occupied(root)

    def search_references(self, query: str, *, limit: int = 20) -> list[dict[str, Any]]:
        """Search the project checkout. Does not create a session or a worktree."""

        from ..workspace.references import search_file_references

        return search_file_references(self.project_root, query, limit=limit)

    def get(self, session_id: str) -> OpenSession:
        with self._lock:
            self._prune_closed_locked()
            opened = self._sessions.get(session_id)
        if opened is None:
            raise SessionDirectoryError("session is not active", kind="not_found")
        return opened

    def active(self, session_id: str) -> OpenSession | None:
        """The session if it is open here and can still be used, so not while it closes."""
        with self._lock:
            opened = self._sessions.get(session_id)
        if opened is None or not opened.service.summary()["active"]:
            return None
        return opened

    def other_active(self, session_id: str) -> OpenSession | None:
        """Another session still open here, the last used first."""
        with self._lock:
            open_ids = [key for key in self._sessions if key != session_id and not is_side_session(key)]
        others = [opened for key in open_ids if (opened := self.active(key)) is not None]
        return max(others, key=lambda opened: opened.service.last_activity, default=None)

    def close(self, session_id: str) -> dict[str, Any]:
        if not is_side_session(session_id):
            with self._lock:
                sides = self._open_sides_locked(session_id)
            for side_id in sides:
                self.close(side_id)
        with self._lock:
            opened = self._sessions.get(session_id)
        if opened is None:
            return {
                "session_id": session_id,
                "lifecycle": "closed",
                "status": "closed",
                "execution": "idle",
                "active": False,
            }
        self.coordinator.cancel_waiters(session_id=session_id)
        finished = opened.close(wait_timeout=5)
        summary = opened.service.summary()
        if finished:
            with self._lock:
                current = self._sessions.get(session_id)
                if current is opened:
                    self._sessions.pop(session_id, None)
        return summary

    def forget_trials(self) -> None:
        """Delete the conversations on a workbench that nobody has open, which a stopped process could not."""
        self.copies.remove_left_behind()
        for session_id in self.checkpoints.trial_session_ids():
            with self._lock:
                if session_id in self._sessions:
                    continue
            if self.runs_elsewhere(session_id):
                continue
            try:
                self.delete(session_id)
            except SessionDirectoryError as exc:
                logger.info("could not delete the trial conversation %s: %s", session_id, exc)

    def list_sessions(self, *, archived: bool = False) -> list[dict[str, Any]]:
        """Sessions for the main list, or with ``archived`` only the archived ones."""
        with self._lock:
            self._prune_closed_locked()
            opened = {key: value for key, value in self._sessions.items() if _listed(key)}
        active = {}
        for key, value in opened.items():
            active[key] = {**value.service.summary(), "recoverable": True}
            if value.attached:
                active[key]["running_in"] = _running_in(value.owner)
        for owner in self.links.owners():
            if owner.session_id not in active and _listed(owner.session_id) and self.checkpoints.exists(owner.session_id):
                active[owner.session_id] = self._summary_elsewhere(owner)
        results = list(active.values())
        if archived:
            results = []
        for saved in self.checkpoints.list_recent_sessions(limit=100):
            if bool(saved.get("archived")) != archived:
                continue
            live = active.get(saved["session_id"])
            if live is not None:
                # The live summary has no clock of its own; the checkpoint's
                # time lets lists order open sessions among closed ones.
                live.setdefault("talked_at", saved["talked_at"])
                if live.get("user_goal") is None:  # its owner did not answer
                    live.update({key: saved[key] for key in ("user_goal", "environment") if key in saved})
                continue
            results.append({
                **saved,
                # Keep the run outcome; "status" describes the session lifecycle.
                "agent_status": saved.get("status"),
                "active": False, "status": "closed", "lifecycle": "closed",
            })
        return results

    def _summary_elsewhere(self, owner: SessionOwner) -> dict[str, Any]:
        """What a list shows of a session another process runs, also when that one does not answer."""
        summary: dict[str, Any] = {
            "session_id": owner.session_id, "lifecycle": "open", "execution": "idle", "status": "idle",
            "active": True, "user_goal": None, "execution_root": owner.execution_root,
            "project_root": str(self.project_root),
        }
        if self._summaries.get(owner.token, 0.0) <= time.monotonic():
            try:
                summary = ask_summary(self.links, owner, timeout=_SUMMARY_SECONDS)
            except LinkError as exc:
                logger.debug("process %s did not describe its session: %s", owner.pid, exc)
                self._summaries[owner.token] = time.monotonic() + _SUMMARY_RETRY_SECONDS
        return {**summary, "recoverable": True, "running_in": _running_in(owner)}

    def can_open_run(self, run_id: str) -> bool:
        return self.checkpoints.exists(run_id) or run_conversations(self.project_root).exists(run_id)

    def _continue_run(self, run_id: str) -> None:
        """A finished scheduled run that someone goes on with becomes a session like any other."""
        if self.checkpoints.exists(run_id):
            return
        kept = run_conversations(self.project_root)
        if not kept.exists(run_id):
            return
        try:
            self.checkpoints.save(kept.load(run_id))
        except CheckpointError as exc:
            raise SessionDirectoryError(str(exc), kind="not_found") from exc
        kept.delete(run_id)

    def run_history(self, run_id: str) -> dict[str, Any]:
        with self._lock:
            hosts = tuple(self._hosts.values())
        for host in hosts:
            try:
                return host.run_history(run_id)
            except KeyError:
                continue
        store = open_autonomy_store(self.project_root, "__history_query__")
        try:
            return store.run_history(run_id)
        except JobNotFoundError as exc:
            raise SessionDirectoryError("durable run not found", kind="not_found") from exc
        finally:
            store.close()

    def relabel(self, session_id: str, label: str) -> dict[str, Any]:
        """Rename a live or closed session without starting execution."""

        cleaned = label.strip()
        if not cleaned:
            raise SessionDirectoryError("label is required")
        with self._lock:
            opened = self._sessions.get(session_id)
        if opened is not None:
            return opened.service.relabel(cleaned)
        if (owner := self._owner_elsewhere(session_id)) is not None:
            return self._relabel_elsewhere(owner, cleaned)
        self._continue_run(session_id)
        with self._while_closed(session_id):
            try:
                return self.checkpoints.relabel(session_id, cleaned)
            except CheckpointError as exc:
                raise SessionDirectoryError(str(exc), kind="not_found") from exc

    def _relabel_elsewhere(self, owner: SessionOwner, label: str) -> dict[str, Any]:
        """Its owner writes the checkpoint, so the name has to come from there."""
        link: Link | None = None
        try:
            link = self._dial(owner)
            answer = _single_call(link, "relabel", label)
        except (LinkError, SessionServiceError) as exc:
            raise _open_elsewhere(owner.session_id, owner, "error.session_unreachable") from exc
        finally:
            if link is not None:
                link.end()
        return answer

    def archive(self, session_id: str, *, merged: str = "") -> ArchiveResult:
        """Close the session, clean up its worktree, and hide it from the main list.

        ``merged`` is the commit of its branch whose work is in another branch by now.
        """
        with self._released(session_id, "archived", merged) as result:
            try:
                self.checkpoints.set_archived(session_id, True)
            except CheckpointError as exc:
                raise SessionDirectoryError(str(exc), kind="not_found") from exc
        return result

    def unarchive(self, session_id: str) -> None:
        with self._lock:
            opened = session_id in self._sessions
        if opened or self._owner_elsewhere(session_id) is not None:
            return  # opening it did that already
        with self._while_closed(session_id):
            try:
                self.checkpoints.set_archived(session_id, False)
            except CheckpointError as exc:
                raise SessionDirectoryError(str(exc), kind="not_found") from exc

    def delete(self, session_id: str) -> ArchiveResult:
        """Close the session, clean up its worktree, and remove everything it stored."""
        with self._released(session_id, "deleted") as result:
            self._remove_agent_worktrees(session_id)
            try:
                self.checkpoints.delete(session_id)
            except CheckpointError as exc:
                raise SessionDirectoryError(str(exc), kind="not_found") from exc
            for side_id in self._side_ids(session_id):
                self.delete_side(session_id, side_id)
            delete_session_files(self.project_root, session_id)
            self._forget_requests(session_id)
            self._end_schedules_of(session_id)
        return result

    def _remove_agent_worktrees(self, session_id: str) -> None:
        """Give back the directories of its subagents. What nobody merged stays on their branches."""
        worktrees = agent_worktrees(self.project_root)
        try:
            waiting = self.checkpoints.load(session_id).control_plane.tree() if worktrees is not None else []
        except CheckpointError:
            return
        while waiting:
            node = waiting.pop()
            waiting += node["children"]
            if not node["worktree"]:
                continue
            context = ProjectContext(
                project_root=self.project_root, execution_root=Path(node["worktree"]), environment="worktree",
                base_commit=node["base_commit"], branch_name=node["branch"],
            )
            try:
                worktrees.remove(context, keep_work=context.execution_root.is_dir() and bool(worktrees.changed_files(context)))
            except WorktreeError:
                logger.warning("the worktree %s of a subagent was not removed", node["worktree"], exc_info=True)

    def move(self, session_id: str, environment: str, *, carry: bool = True) -> None:
        """Take a session with its branch and uncommitted work to the project checkout or to a worktree of its own.

        A refusal changes nothing, and an open session stays open. Otherwise it is closed; opening it again goes on
        in the other directory.
        """
        if environment not in {"local", "worktree"}:
            raise SessionDirectoryError("environment must be local or worktree")
        if is_side_session(session_id):
            raise SessionDirectoryError("a side conversation goes with its main session")
        if (owner := self._owner_elsewhere(session_id)) is not None:
            raise _open_elsewhere(session_id, owner)
        sides = self._side_ids(session_id)
        for open_id in (session_id, *sides):
            opened = self.active(open_id)
            if opened is None:
                continue
            if opened.attached or not opened.service.is_evictable():
                raise coded(
                    SessionDirectoryError("wait until the session is idle, with nothing running in the background", kind="conflict"),
                    "error.move_busy",
                )
            opened.service.persist()
        old = self._saved_context(session_id)
        if old.environment == environment:
            raise SessionDirectoryError("the session works there already", kind="conflict")
        worktree = self.worktrees.path_of(session_id)
        if old.environment == "worktree" and old.execution_root != worktree:
            raise SessionDirectoryError("only the owning session can move this worktree", kind="conflict")
        fresh = environment == "worktree" and not worktree.is_dir() and not old.branch_name
        with self._holding(session_id, self.project_root, worktree):
            if environment == "local":
                self._close_host(old.execution_root.resolve())
            try:
                new = self.worktrees.move(session_id, old, environment, carry=carry)
            except WorktreeError as exc:
                raise SessionDirectoryError(str(exc), kind="conflict") from exc
            for side_id in sides:
                self._close_side(side_id)
            self._closed_context(session_id)
            for saved_id in (session_id, *sides):
                with self._while_closed(saved_id):
                    saved = self._load(saved_id)
                    saved.relocate(new)
                    if saved.message_records:
                        saved.append_message({"role": "user", "content": moved_message(
                            environment, old.execution_root, new.execution_root, branch=new.branch_name or "", carried=carry,
                        )}, source=SESSION_MOVED_SOURCE)
                    self.checkpoints.save(saved)
        if fresh:
            with self._lock:
                self._unprepared.add(session_id)

    def branches(self) -> list[dict[str, object]]:
        """The branches of the project, for choosing what its checkout has."""
        return self.worktrees.branches()

    def switch_branch(self, branch: str, *, create: bool = False) -> str:
        """Change the branch of the project checkout. Every session that works there goes on with it."""
        with self._holding("", self.project_root):
            try:
                return self.worktrees.switch(branch, create=create)
            except WorktreeError as exc:
                raise SessionDirectoryError(str(exc), kind="conflict") from exc

    @contextmanager
    def _holding(self, session_id: str, *roots: Path) -> Iterator[None]:
        """Keep everybody from working in these directories; refuses when somebody does."""
        at_once = threading.Event()
        at_once.set()
        leases = []
        try:
            for root in roots:
                try:
                    leases.append(self.coordinator.acquire(
                        root, kind="move", holder_id=f"move:{session_id}", session_id=session_id,
                        label=f"session {session_id}" if session_id else "a change of branch", cancel=at_once,
                    ))
                except DirectoryWaitCancelled as exc:
                    raise coded(
                        SessionDirectoryError(f"somebody is working in {root}", kind="conflict"),
                        "error.move_in_use", path=root,
                    ) from exc
            yield
        finally:
            for lease in leases:
                lease.release()

    @contextmanager
    def _released(self, session_id: str, reason: str, merged: str = "") -> Iterator[ArchiveResult]:
        """Close a session, give back its execution directory, and keep everyone from opening it meanwhile."""
        if (owner := self._owner_elsewhere(session_id)) is not None:
            raise _open_elsewhere(session_id, owner)
        if is_side_session(session_id):
            # It never owns the directory that would be given back here.
            raise SessionDirectoryError("a side conversation goes with its main session")
        for side_id in self._side_ids(session_id):
            self._close_side(side_id)
        self._sharing.expect_end(session_id, reason)
        context = self._closed_context(session_id)
        with self._while_closed(session_id):
            yield self._release(session_id, context, merged)

    def _close_host(self, root: Path) -> None:
        """End what runs the schedules of a worktree that is about to go."""
        with self._lock:
            host = self._hosts.get(root)
        if host is None:
            return
        if host.has_active_work():
            raise SessionDirectoryError(
                "worktree is still referenced by an active automation host",
                kind="busy",
            )
        if not host.close():
            raise SessionDirectoryError(
                "worktree automation host is still closing", kind="busy",
            )
        with self._lock:
            if self._hosts.get(root) is host:
                self._hosts.pop(root, None)

    def _closed_context(self, session_id: str) -> ProjectContext:
        """Close the session if it runs here. Returns where it worked."""
        with self._lock:
            opened = self._sessions.get(session_id)
        if opened is not None:
            context = opened.runtime.project_context
            self.close(session_id)
            with self._lock:
                if session_id in self._sessions:
                    raise SessionDirectoryError(
                        "session is still closing and its execution directory is in use",
                        kind="busy",
                    )
        else:
            context = self._saved_context(session_id)
        return context

    def _saved_context(self, session_id: str) -> ProjectContext:
        try:
            saved = self.checkpoints.load(session_id)
        except CheckpointError as exc:
            raise SessionDirectoryError(str(exc), kind="not_found") from exc
        return ProjectContext(
            project_root=saved.project_root or self.project_root,
            execution_root=saved.workspace_dir,
            environment=saved.environment,
            base_commit=saved.base_commit,
            base_branch=saved.base_branch,
            branch_name=saved.branch_name,
        )

    def _release(self, session_id: str, context: ProjectContext, merged: str = "") -> ArchiveResult:
        """Give back the execution directory of a closed session, refusing while it is in use."""
        root = context.execution_root.resolve()
        others = [owner for owner in self.links.owners() if Path(owner.execution_root) == root]
        with self._lock:
            users = [
                item.session_id for item in self._sessions.values()
                if item.execution_root == root
            ]
        if context.environment == "copy":
            self._close_host(root)
            self.copies.remove(session_id)
            return ArchiveResult(removed=True, retained=False, reason="the copy was thrown away", path=root)
        if context.environment != "worktree":
            # A checkout is never removed, and its host runs the schedules of the project: leave both.
            if context.branch_name:
                self.worktrees.remove_left_behind(session_id)
            return self.worktrees.archive(context)
        if root != self.worktrees.path_of(session_id):
            # A continued scheduled run can use its source worktree without owning it.
            return ArchiveResult(
                removed=False, retained=True, reason="worktree belongs to another session",
                path=root, branch_name=context.branch_name,
            )
        if users:
            raise SessionDirectoryError(
                "worktree is still used by an open session", kind="busy",
            )
        if others:
            raise _open_elsewhere(others[0].session_id, others[0], "error.worktree_used_elsewhere")
        if self.coordinator.occupied(root):
            raise SessionDirectoryError(
                "worktree still has an executing task", kind="busy",
            )
        self._close_host(root)
        lock = host_lock(task_db_path(self.project_root), root)
        try:
            lock.acquire()
        except FileLockUnavailable as exc:
            raise coded(
                SessionDirectoryError("another Wright process runs the scheduled tasks of this worktree", kind="busy"),
                "error.worktree_host_elsewhere", path=root,
            ) from exc
        try:
            return self.worktrees.archive(context, merged)
        finally:
            lock.release()

    def begin_shutdown(self) -> None:
        """Ask every open session to close, without waiting for any of them.

        A closing session may still be waiting for a model (its last memory
        extraction, say). Asking all of them first lets those waits overlap.
        """
        with self._lock:
            sessions = list(self._sessions.values())
        for opened in sessions:
            try:
                opened.close(wait_timeout=0)
            except Exception:
                logger.exception("session close during directory shutdown failed")

    def shutdown(self, *, deadline: float | None = None) -> None:
        """Close every session and host. The wait for sessions is shared, not per session."""
        self.begin_shutdown()
        if deadline is None:
            deadline = time.monotonic() + SHUTDOWN_WAIT_SECONDS
        with self._lock:
            self._closing = True
            sessions = list(self._sessions.values())
            self._sessions.clear()
            hosts = list(self._hosts.values())
            self._hosts.clear()
        for opened in sessions:
            try:
                opened.close(wait_timeout=max(0.0, deadline - time.monotonic()))
            except Exception:
                logger.exception("session close during directory shutdown failed")
        for host in hosts:
            host.close()

    def _request_lock(self, request_id: str) -> threading.Lock:
        with self._lock:
            lock = self._request_locks.get(request_id)
            if lock is None:
                lock = threading.Lock()
                self._request_locks[request_id] = lock
            return lock

    def _request_path(self) -> Path:
        return session_dir(self.project_root) / "open_requests.json"

    def _reuse_request(self, request_id: str) -> str | None:
        path = self._request_path()
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(data, dict):
            return None
        session_id = data.get(request_id)
        if not isinstance(session_id, str) or not session_id:
            return None
        with self._lock:
            if session_id in self._sessions:
                return session_id
        try:
            self.checkpoints.load(session_id)
        except CheckpointError:
            return None
        return session_id

    def _forget_requests(self, session_id: str) -> None:
        path = self._request_path()
        if not path.is_file():
            return
        try:
            with changing_json(path) as requests:
                for key in [key for key, value in requests.items() if value == session_id]:
                    del requests[key]
        except OSError as exc:
            logger.warning("requests of a deleted session not forgotten: %s", exc)

    def _remember_request(self, request_id: str, session_id: str) -> None:
        with changing_json(self._request_path()) as requests:
            requests[request_id] = session_id

    def _runtime_config(
        self, *, context: ProjectContext, model: str | None, resume: str | None,
    ) -> RuntimeConfig:
        base = self.base_args
        hooks = getattr(base, "hooks_config", None)
        workspace = context.execution_root
        return RuntimeConfig(
            workspace=workspace,
            execution_mode=getattr(base, "execution_mode", None),
            resume=resume,
            continue_latest=False,
            no_session_persistence=bool(getattr(base, "no_session_persistence", False)),
            hooks_config=Path(hooks) if hooks else None,
            model=model,
            transport=getattr(base, "transport", None),
            trust_project_mcp=bool(getattr(base, "trust_project_mcp", False)),
            with_rag=bool(getattr(base, "with_rag", False)),
            mode=str(getattr(base, "mode", "coding") or "coding"),
            start=getattr(base, "start_permissions", None),
        )

    def _rollback_worktree(self, created: bool, context: ProjectContext | None) -> None:
        if not created or context is None:
            return
        try:
            self.worktrees.archive(context)
        except Exception:
            logger.exception("failed to roll back worktree %s", context.execution_root)


def _running_in(owner: SessionOwner) -> dict[str, Any]:
    return {"interface": owner.interface, "pid": owner.pid}


def _single_call(link: Link, name: str, *args: Any) -> Any:
    """One operation on a session that is not opened here. Nothing else reads the connection."""
    link.channel.send({"call": 1, "target": "service", "name": name, "args": list(args), "kwargs": {}})
    while "reply" not in (message := link.channel.receive(timeout=5.0)):
        pass
    if "error" in message:
        raise unpack_error(message["error"])
    return unpack(message.get("result"))


__all__ = ["OpenSession", "SessionDirectory", "SessionDirectoryError"]
