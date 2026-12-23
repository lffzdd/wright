"""Process-local catalog of open sessions and their execution hosts.

Web and TUI both open sessions through this service. It keeps the active
runtime capacity, the shared directory coordinator, and ApplicationHost
instances. HTTP status codes and terminal widgets stay in the adapters.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import threading
import time
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from ...common.errors import coded
from ...core.paths import project_id, session_dir
from ...domain.gateway.scheduling import JobNotFoundError
from ...domain.model.llm.model_adapters import process_model_name
from ...domain.model.session import HistoryRewriteError
from ...domain.model.session.errors import CheckpointError
from ...domain.model.settings import SettingsError
from ...domain.model.workspace.project import ProjectContext
from ...domain.model.workspace.worktree import ArchiveResult, WorktreeError
from ..composition.host import ApplicationHost, ProjectHostBusyError
from ..composition.runtime import (
    RuntimeAssemblyError,
    RuntimeConfig,
    WrightRuntime,
    assemble_runtime,
    model_choices,
    shutdown_runtime,
)
from ..composition.settings import load_settings, permission_defaults
from ..composition.stores import (
    copy_session_attachments,
    delete_session_files,
    open_autonomy_store,
    project_checkpoints,
    project_worktrees,
)
from ..execution.directory import DirectoryExecutionCoordinator
from ..permission.defaults import PermissionDefaultsError
from ..session_runtime.publisher import EventPublisher
from ..workspace.timeline import project_subagent_timeline
from .opening import OpenIntentError, load_resume_checkpoint, resolve_new_environment
from .service import SessionService

logger = logging.getLogger(__name__)

AssembleRuntime = Callable[..., WrightRuntime]

# How long leaving the process waits for open sessions to finish closing.
SHUTDOWN_WAIT_SECONDS = 5.0


class SessionDirectoryError(RuntimeError):
    def __init__(self, message: str, *, kind: str = "error") -> None:
        super().__init__(message)
        self.kind = kind


def _already_open(session_id: str) -> SessionDirectoryError:
    return coded(
        SessionDirectoryError("session is already active", kind="conflict"),
        "error.session_open", session_id=session_id,
    )


@dataclass
class OpenSession:
    """One live conversation. The runtime stays behind the session service."""

    runtime: WrightRuntime
    service: SessionService
    execution_root: Path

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
    ) -> None:
        if capacity <= 0:
            raise ValueError("session capacity must be positive")
        self.project_root = project_root.expanduser().resolve()
        if not self.project_root.is_dir():
            raise coded(
                SessionDirectoryError(f"workspace does not exist: {self.project_root}"),
                "error.directory_missing", path=self.project_root,
            )
        self.capacity = capacity
        self.base_args = base_args or argparse.Namespace()
        self.coordinator = coordinator or DirectoryExecutionCoordinator()
        self.worktrees = project_worktrees(self.project_root)
        self.checkpoints = project_checkpoints(self.project_root)
        self._assemble = assemble
        self._sessions: dict[str, OpenSession] = {}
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

    def _make_room(self) -> None:
        """Close the least recently used idle session when capacity is full."""
        with self._lock:
            self._prune_closed_locked()
            if len(self._sessions) < self.capacity:
                return
            candidates = []
            for opened in self._sessions.values():
                service = getattr(opened, "service", None)
                evictable = getattr(service, "is_evictable", None)
                if callable(evictable) and evictable():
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
        try:
            default_permission_mode = permission_defaults(self.project_root).describe()["mode"]
        except PermissionDefaultsError:
            # A session would stop on the same file; the composer just shows the usual default.
            default_permission_mode = "default"
        with self._lock:
            self._prune_closed_locked()
            active_count = len(self._sessions)
        return {
            "project_id": project_id(self.project_root),
            "name": self.project_root.name,
            "project_root": str(self.project_root),
            "git": self.worktrees.is_git,
            "capacity": self.capacity,
            "active_count": active_count,
            "default_environment": "local",
            "dirty_checkout": bool(
                self.worktrees.is_git
                and self.worktrees.inspect(ProjectContext.local(self.project_root))["dirty"]
            ),
            "default_model": base_model,
            "default_execution": getattr(self.base_args, "execution_mode", None) or settings.sandbox.default_execution,
            "default_permission_mode": default_permission_mode,
            "models": list(model_choices(llm)),
            **_git_fields(self.project_root),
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
    ) -> OpenSession:
        """Open a new local session, an explicit worktree, or a saved checkpoint.

        An empty ``resume`` keeps the caller's choice intent. ``continue_latest``
        loads the newest checkpoint. Neither path changes the saved environment.
        A repeated ``client_request_id`` returns the session already created for it.
        """

        request_lock = (
            self._request_lock(client_request_id) if client_request_id else nullcontext()
        )
        with request_lock:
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
    ) -> OpenSession:
        if client_request_id:
            reused = self._reuse_request(client_request_id)
            if reused is not None and reused in self._sessions:
                return self.get(reused)
            if reused is not None and resume is None and not continue_latest:
                resume = reused
        created_worktree = False
        context: ProjectContext | None = None
        self._make_room()
        with self._lock:
            self._prune_closed_locked()
            if len(self._sessions) >= self.capacity:
                raise SessionDirectoryError(
                    f"All {self.capacity} session slots are busy with running work; "
                    "stop or close one before opening another",
                    kind="capacity",
                )
            resume_id = (resume or "").strip()
            if resume_id and resume_id in self._sessions:
                raise _already_open(resume_id)
            try:
                saved = load_resume_checkpoint(
                    self.checkpoints,
                    resume=resume,
                    continue_latest=continue_latest,
                    resume_chooser=resume_chooser,
                )
            except OpenIntentError as exc:
                raise SessionDirectoryError(str(exc), kind=exc.kind) from exc
            if saved is not None:
                if saved.session_id in self._sessions:
                    raise _already_open(saved.session_id)
                saved_project = (saved.project_root or self.project_root).resolve()
                if saved_project != self.project_root:
                    raise SessionDirectoryError("checkpoint belongs to a different project")
                context = ProjectContext(
                    project_root=saved_project,
                    execution_root=Path(saved.workspace_dir),
                    environment=saved.environment,
                    base_commit=saved.base_commit,
                    branch_name=saved.branch_name,
                )
                if not context.execution_root.is_dir():
                    raise coded(SessionDirectoryError(
                        "execution directory is no longer available; the checkpoint can still be viewed",
                        kind="history_only",
                    ), "error.session_directory_missing", path=context.execution_root)
                session_id = saved.session_id
            else:
                session_id = session_id or uuid4().hex[:12]
                try:
                    selected = resolve_new_environment(
                        environment, git=self.worktrees.is_git,
                    )
                except OpenIntentError as exc:
                    raise SessionDirectoryError(str(exc), kind=exc.kind) from exc
                if workspace is not None:
                    requested = workspace.expanduser().resolve()
                    if requested != self.project_root:
                        raise SessionDirectoryError(
                            "workspace must be the project root; execution directory is chosen separately",
                        )
                if selected == "worktree":
                    context = self.worktrees.create(session_id)
                    created_worktree = True
                else:
                    context = ProjectContext.local(self.project_root)
            assert context is not None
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
                    resume_chooser=resume_chooser,
                )
            except ProjectHostBusyError as exc:
                self._rollback_worktree(created_worktree, context)
                raise SessionDirectoryError(str(exc), kind="host_busy") from exc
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
            try:
                from ..workspace.journal import SessionChangeJournal

                SessionChangeJournal(runtime.session_state).ensure_baseline()
            except Exception:
                logger.exception("change baseline was not captured")
            opened = OpenSession(
                runtime=runtime,
                service=SessionService(runtime, shutdown=shutdown_runtime),
                execution_root=root,
            )
            try:
                opened.service.start()
            except BaseException:
                shutdown_runtime(runtime)
                self._rollback_worktree(created_worktree, context)
                if retained_host is None and host.state != "closed":
                    host.close()
                raise
            with self._lock:
                self._prune_closed_locked()
                conflict = session_id in self._sessions
                over_capacity = len(self._sessions) >= self.capacity
                if not conflict and not over_capacity:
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
        if client_request_id:
            self._remember_request(client_request_id, opened.session_id)
        return opened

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
            saved, _saved_at = self.checkpoints.load_with_saved_at(session_id)
        except CheckpointError as exc:
            raise SessionDirectoryError(str(exc), kind="not_found") from exc
        view = project_subagent_timeline(saved, task_id)
        if view is None:
            raise SessionDirectoryError(f"no transcript kept for subagent {task_id}", kind="not_found")
        return view

    def preview(self, session_id: str) -> dict[str, Any]:
        """Read a checkpoint without starting a runtime or a worktree."""

        try:
            saved, saved_at = self.checkpoints.load_with_saved_at(session_id)
        except CheckpointError as exc:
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
                "interaction_mode": saved.authorization.interaction_mode,
                "permission_mode": saved.authorization.permission_mode,
                "environment": saved.environment,
                "execution_mode": saved.execution_mode,
                "execution_root": str(execution_root),
                "project_root": str(saved_project),
                "base_commit": saved.base_commit,
                "branch_name": saved.branch_name,
                "recoverable": execution_root.is_dir(),
            },
        }

    def read_root(self, session_id: str) -> Path:
        """Return a saved session's execution directory for read-only file access.

        This does not start a runtime. The directory must still be the one Wright
        would resume into: the project root for a local session, or a worktree
        Wright created for this project. Anything else is refused, never replaced
        with the current checkout.
        """

        with self._lock:
            opened = self._sessions.get(session_id)
        if opened is not None:
            return Path(opened.runtime.session_state.workspace_dir).resolve()
        try:
            saved = self.checkpoints.load(session_id)
        except CheckpointError as exc:
            raise SessionDirectoryError(str(exc), kind="not_found") from exc
        saved_project = (saved.project_root or self.project_root).resolve()
        if saved_project != self.project_root:
            raise SessionDirectoryError("checkpoint belongs to a different project")
        try:
            context = ProjectContext(
                project_root=saved_project,
                execution_root=Path(saved.workspace_dir),
                environment=saved.environment,
                base_commit=saved.base_commit,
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
        return context.execution_root

    def fork(self, session_id: str, message_id: str | None = None) -> str:
        """Save a new session holding ``session_id``'s history up to the turn
        that contains ``message_id`` (all of it when omitted); returns its id.

        The fork works in the same checkout. Files are not copied.
        """
        with self._lock:
            opened = self._sessions.get(session_id)
        if opened is not None:
            if not opened.service.is_evictable():
                raise SessionDirectoryError(
                    "wait until the session is idle before forking it", kind="conflict",
                )
            opened.service.persist()
        try:
            saved = self.checkpoints.load(session_id)
        except CheckpointError as exc:
            raise SessionDirectoryError(str(exc), kind="not_found") from exc
        saved_project = (saved.project_root or self.project_root).resolve()
        if saved_project != self.project_root:
            raise SessionDirectoryError("checkpoint belongs to a different project")
        if saved.environment != "local":
            # Two sessions sharing one worktree would remove it from under
            # each other when either is archived.
            raise SessionDirectoryError("only sessions in the project checkout can be forked")
        fork_id = uuid4().hex[:12]
        try:
            end = saved.turn_end_index(message_id) if message_id else len(saved.message_records)
            forked = saved.detach_as_fork(fork_id, end=end)
        except HistoryRewriteError as exc:
            raise SessionDirectoryError(str(exc)) from exc
        if forked.attachments:
            forked.attachments = copy_session_attachments(
                self.project_root, session_id, fork_id, forked.attachments,
            )
        self.checkpoints.save(forked)
        return fork_id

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
            open_ids = [key for key in self._sessions if key != session_id]
        others = [opened for key in open_ids if (opened := self.active(key)) is not None]
        return max(others, key=lambda opened: opened.service.last_activity, default=None)

    def close(self, session_id: str) -> dict[str, Any]:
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

    def list_sessions(self, *, archived: bool = False) -> list[dict[str, Any]]:
        """Sessions for the main list, or with ``archived`` only the archived ones."""
        with self._lock:
            self._prune_closed_locked()
            active = {
                key: {**value.service.summary(), "recoverable": True}
                for key, value in self._sessions.items()
            }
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
                if saved.get("saved_at"):
                    live.setdefault("saved_at", saved["saved_at"])
                continue
            results.append({
                **saved,
                # Keep the run outcome; "status" describes the session lifecycle.
                "agent_status": saved.get("status"),
                "active": False, "status": "closed", "lifecycle": "closed",
            })
        return results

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
            opened.runtime.session_state.session_label = cleaned
            opened.service.persist()
            return opened.service.summary()
        try:
            return self.checkpoints.relabel(session_id, cleaned)
        except CheckpointError as exc:
            raise SessionDirectoryError(str(exc), kind="not_found") from exc

    def archive(self, session_id: str) -> ArchiveResult:
        """Close the session, clean up its worktree, and hide it from the main list."""
        result = self._release(session_id)
        try:
            self.checkpoints.set_archived(session_id, True)
        except CheckpointError as exc:
            raise SessionDirectoryError(str(exc), kind="not_found") from exc
        return result

    def unarchive(self, session_id: str) -> None:
        try:
            self.checkpoints.set_archived(session_id, False)
        except CheckpointError as exc:
            raise SessionDirectoryError(str(exc), kind="not_found") from exc

    def delete(self, session_id: str) -> ArchiveResult:
        """Close the session, clean up its worktree, and remove everything it stored."""
        result = self._release(session_id)
        try:
            self.checkpoints.delete(session_id)
        except CheckpointError as exc:
            raise SessionDirectoryError(str(exc), kind="not_found") from exc
        delete_session_files(self.project_root, session_id)
        self._forget_requests(session_id)
        return result

    def _release(self, session_id: str) -> ArchiveResult:
        """Close a session and give back its execution directory, refusing while in use."""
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
            try:
                saved = self.checkpoints.load(session_id)
            except CheckpointError as exc:
                raise SessionDirectoryError(str(exc), kind="not_found") from exc
            context = ProjectContext(
                project_root=saved.project_root or self.project_root,
                execution_root=saved.workspace_dir,
                environment=saved.environment,
                base_commit=saved.base_commit,
                branch_name=saved.branch_name,
            )
        root = context.execution_root.resolve()
        with self._lock:
            users = [
                item.session_id for item in self._sessions.values()
                if item.execution_root == root
            ]
            host = self._hosts.get(root)
        if users and context.environment != "worktree":
            # A checkout is never removed and its host belongs to the sessions
            # still open there (an original and its forks, say): leave both.
            return self.worktrees.archive(context)
        if users:
            raise SessionDirectoryError(
                "worktree is still used by an open session", kind="busy",
            )
        if self.coordinator.occupied(root):
            raise SessionDirectoryError(
                "worktree still has an executing task", kind="busy",
            )
        if host is not None:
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
        return self.worktrees.archive(context)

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
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(loaded, dict):
            return
        kept = {key: value for key, value in loaded.items() if value != session_id}
        if len(kept) == len(loaded):
            return
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(kept), encoding="utf-8")
        os.replace(temporary, path)

    def _remember_request(self, request_id: str, session_id: str) -> None:
        path = self._request_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        current: dict[str, str] = {}
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                loaded = {}
            if isinstance(loaded, dict):
                current = {
                    str(key): str(value)
                    for key, value in loaded.items()
                    if isinstance(key, str) and isinstance(value, str)
                }
        current[request_id] = session_id
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(current), encoding="utf-8")
        os.replace(temporary, path)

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
        )

    def _rollback_worktree(self, created: bool, context: ProjectContext | None) -> None:
        if not created or context is None:
            return
        try:
            self.worktrees.archive(context)
        except Exception:
            logger.exception("failed to roll back worktree %s", context.execution_root)


def _git_fields(root: Path) -> dict[str, Any]:
    try:
        from ..workspace.git_status import summarize_git

        summary = summarize_git(root)
    except Exception:
        logger.exception("git summary failed")
        return {"branch": None, "uncommitted_count": 0}
    return {
        "branch": summary.get("branch"),
        "uncommitted_count": summary.get("uncommitted_count", 0),
    }


__all__ = ["OpenSession", "SessionDirectory", "SessionDirectoryError"]
