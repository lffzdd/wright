"""Application-scoped owner for persisted job runs.

Unlike ``SessionService``, this host has no conversation queue, renderer, or
source Session. A session may create a job definition, but an already persisted
definition is subsequently executed by the host using its own control plane
and background supervisor.

Several processes may have hosts for one execution directory. One of them holds
its lock and runs the jobs of the directory, whether the sessions that defined
them are open here, elsewhere or not at all. The others stand by, and one of
them continues when the holder exits.
"""

from __future__ import annotations

import hashlib
import queue
import threading
from collections.abc import Callable, Sequence
from copy import copy
from dataclasses import dataclass, replace
from pathlib import Path
from uuid import uuid4

from ...core.file_lock import FileLock, FileLockUnavailable
from ...core.logger import get_logger
from ...domain.model.agent.control import AgentControlPlane
from ...domain.model.scheduling import JobRun
from ...domain.model.tool_definition import Tool
from ...domain.model.workspace.project import ProjectContext
from ...infrastructure.llm.llm import LLMClient
from ...infrastructure.persistence.autonomy_store import AutonomyStore
from ...infrastructure.storage.artifacts import ArtifactStore
from ...infrastructure.tools.mcp_client import (
    McpManager,
    McpServerConfig,
)
from ..agent import AgentBackgroundRuntime
from ..execution.directory import (
    DirectoryExecutionCoordinator,
    DirectoryLease,
    DirectoryWaitCancelled,
)
from ..execution.services import RuntimeServices
from ..permission.service import PermissionService
from ..scheduling.scheduler import JobScheduler
from .job_runner import launch_job_run, run_leaves_files_alone

logger = get_logger(__name__)

# How often a host looks whether the lock is free, or whether another session has defined a job.
_WATCH_SECONDS = 1.0


def host_lock(tasks_path: Path, workspace_dir: Path) -> FileLock:
    """The lock of whoever runs the jobs of one execution directory.

    SQLite's atomic claim handles normal concurrent polling; this lock keeps a
    second host from taking a live owner's running rows for crash leftovers. It
    is per execution directory rather than per session, because two hosts on
    one checkout could otherwise write to it at the same time.
    """
    scope = hashlib.sha256(str(workspace_dir.resolve()).encode("utf-8")).hexdigest()[:16]
    return FileLock(tasks_path.parent / f"{scope}.host.lock", blocking=False)


@dataclass(frozen=True)
class ApplicationHostSnapshot:
    project_dir: str
    source_session_ids: tuple[str, ...]
    state: str
    scheduler_host_id: str
    active_runs: int
    # False while another process runs the jobs of this directory.
    runs_jobs: bool = False


class ApplicationHost:
    """Own one explicitly opened project's durable services and workers."""

    def __init__(
        self,
        *,
        workspace_dir: Path,
        project_context: ProjectContext | None = None,
        store: AutonomyStore,
        llm: LLMClient,
        base_tools: Sequence[Tool],
        every_tool: Sequence[Tool] | None = None,
        permission_service: PermissionService,
        mcp_configs: Sequence[McpServerConfig] = (),
        artifact_store: ArtifactStore | None = None,
        on_event: Callable[[str, object], None] | None = None,
        poll_interval: float = 0.5,
        directory_coordinator: DirectoryExecutionCoordinator | None = None,
    ) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.project_context = project_context or ProjectContext.local(self.workspace_dir)
        if self.project_context.execution_root != self.workspace_dir or store.workspace_dir != self.workspace_dir:
            raise ValueError("host, task store and execution directory must agree")
        self.store = store
        self.llm = copy(llm)
        self.base_tools = tuple(base_tools)
        # Those of all blocks, for a run that is done by a work with blocks of its own.
        self.every_tool = tuple(base_tools if every_tool is None else every_tool)
        # Durable work must never borrow the Session's MCP manager: closing a
        # browser session tears that manager down while this host may live on.
        # It connects at the first durable run, so a project without one does
        # not run every server twice.
        self.mcp_manager = McpManager(list(mcp_configs), artifact_store=artifact_store)
        self.artifact_store = artifact_store
        self.permission_service = permission_service.for_background_execution()
        self.event_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.control_plane = AgentControlPlane()
        self.background = AgentBackgroundRuntime(self.event_queue)
        self._on_event = on_event
        self._lock = threading.RLock()
        self._state = "new"
        self._closed = threading.Event()
        self._launches = threading.Condition(self._lock)
        self._launching: set[str] = set()
        self._project_lock: FileLock | None = None
        self._runs_jobs = False
        self._watch_thread: threading.Thread | None = None
        self._event_thread: threading.Thread | None = None
        self._coordinator = directory_coordinator
        self._stop = threading.Event()
        self._poll_interval = poll_interval
        self._host_id = f"host_{uuid4().hex}"
        self._schedulers: dict[str, JobScheduler] = {}
        self._stores: dict[str, AutonomyStore] = {}
        self.scheduler = self.scheduler_for(store)
        self.services = RuntimeServices(
            agent_background=self.background,
            durable_store=store,
            job_scheduler=self.scheduler,
            artifact_store=artifact_store,
        )

    def bind_coordinator(self, coordinator: DirectoryExecutionCoordinator) -> None:
        """Reuse the process directory queue when another session opens this host."""

        with self._lock:
            if self._coordinator is None:
                self._coordinator = coordinator
                return
            if self._coordinator is not coordinator:
                raise RuntimeError(
                    "application host already uses another directory coordinator"
                )

    def scheduler_for(self, store: AutonomyStore) -> JobScheduler:
        """Retain source-session isolation under one execution-directory owner.

        The host takes ownership of the supplied store, including closing a
        redundant connection when a previously opened session is resumed.
        """
        with self._lock:
            if self._state not in {"new", "running"}:
                raise RuntimeError("application host is closing")
            if store.workspace_dir != self.workspace_dir or store.path != self.store.path:
                raise ValueError("task store belongs to another execution environment")
            existing = self._schedulers.get(store.session_id)
            if existing is not None:
                if store is not self._stores.get(store.session_id):
                    store.close()
                return existing
            scheduler = JobScheduler(
                store, self.event_queue, poll_interval=self._poll_interval,
                host_id=self._host_id,
                dispatch_run=lambda run_id: self._dispatch(run_id, scheduler),
                claim_run=lambda: self._claim_next_run(scheduler),
            )
            store.claim_jobs()
            self._stores[store.session_id] = store
            self._schedulers[store.session_id] = scheduler
            if self._state == "running":
                try:
                    scheduler.start(run_jobs=self._runs_jobs)
                except Exception:
                    self._schedulers.pop(store.session_id, None)
                    self._stores.pop(store.session_id, None)
                    scheduler.close()
                    store.close()
                    raise
            return scheduler

    def retained_store(self, session_id: str) -> AutonomyStore:
        """Return the store connection this host kept for a source session.

        ``scheduler_for`` may close a redundant connection when a session is
        resumed. Callers that still need the shared task database use this,
        not a store hanging off the scheduler.
        """
        with self._lock:
            store = self._stores.get(session_id)
            if store is None:
                raise RuntimeError(f"application host has no task store for {session_id}")
            return store

    def _claim_next_run(self, scheduler: JobScheduler) -> JobRun | None:
        # Claim and the shared capacity check must be indivisible across all
        # source sessions: per-session limits alone allow concurrent writers.
        with self._lock:
            if self._state != "running" or not self._runs_jobs or self._active_runs() >= 1:
                return None
            return scheduler.claim_next_run()

    def _active_runs(self) -> int:
        with self._lock:
            if self._state == "closed":
                return 0
            return sum(scheduler.count_active_runs() for scheduler in self._schedulers.values())

    def has_active_work(self) -> bool:
        with self._lock:
            if self._state == "closed":
                return False
            if self._state == "closing":
                return True
            return bool(self._active_runs()) or any(
                scheduler.has_active_job()
                for scheduler in self._schedulers.values()
            )

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    def start(self) -> None:
        try:
            # Keep new source registrations behind lock initialization.
            # Scheduler threads may start here, but cannot claim until this
            # lock is released with the host fully assembled.
            with self._lock:
                if self._state == "running":
                    return
                if self._state != "new":
                    raise RuntimeError("application host cannot be restarted after close")
                if self._acquire_project_lock():
                    self._runs_jobs = True
                else:
                    logger.info("another Wright runs the scheduled tasks of %s; standing by", self.workspace_dir)
                self._event_thread = threading.Thread(
                    target=self._forward_events, name="wright-application-events", daemon=True
                )
                self._event_thread.start()
                self._state = "running"
                for scheduler in self._schedulers.values():
                    scheduler.start(run_jobs=self._runs_jobs)
                self._watch_thread = threading.Thread(
                    target=self._watch, name="wright-application-watch", daemon=True
                )
                self._watch_thread.start()
        except Exception:
            with self._lock:
                if self._state in {"closing", "closed"}:
                    raise
                self._state = "failed"
            self.close()
            raise

    def _acquire_project_lock(self) -> bool:
        """Whether this host now runs the jobs of the directory. The system frees the lock if its process dies."""
        lock = host_lock(self.store.path, self.workspace_dir)
        try:
            lock.acquire()
        except FileLockUnavailable:
            return False
        self._project_lock = lock
        return True

    def _watch(self) -> None:
        """Take over when the holder is gone; as the holder, look after every job of the directory."""
        while not self._stop.wait(_WATCH_SECONDS):
            try:
                if not self._runs_jobs and not self._take_over():
                    continue
                self._adopt_sources()
            except Exception as exc:
                logger.warning("application host watch failed", exc_info=True)
                self._publish("AUTONOMY_ERROR", f"{type(exc).__name__}: {exc}")

    def _take_over(self) -> bool:
        with self._lock:
            if self._state != "running" or not self._acquire_project_lock():
                return False
            self._runs_jobs = True
            schedulers = tuple(self._schedulers.values())
        logger.info("now running the scheduled tasks of %s", self.workspace_dir)
        for scheduler in schedulers:
            scheduler.run_jobs()
        return True

    def _adopt_sources(self) -> None:
        for session_id in self.store.sources_with_work():
            with self._lock:
                if self._state != "running":
                    return
                if session_id not in self._schedulers:
                    self.scheduler_for(AutonomyStore(
                        self.store.path, session_id=session_id, workspace_dir=self.workspace_dir,
                    ))

    def _release_project_lock(self) -> None:
        lock, self._project_lock = self._project_lock, None
        if lock is not None:
            lock.release()

    def _dispatch(self, run_id: str, scheduler: JobScheduler) -> None:
        """Launch a claimed run without borrowing a source Session resource."""
        with self._lock:
            if self._state != "running":
                return
            coordinator = self._coordinator
            self._launching.add(run_id)
        if coordinator is None:
            self._launch_when_directory_free(run_id, scheduler, coordinator)
            return
        try:
            threading.Thread(
                target=self._launch_when_directory_free,
                args=(run_id, scheduler, coordinator),
                name=f"wright-directory-{run_id[:8]}",
                daemon=True,
            ).start()
        except Exception as exc:
            try:
                self._launch_failed(run_id, scheduler, exc)
            finally:
                self._end_launch(run_id)

    def _end_launch(self, run_id: str) -> None:
        with self._launches:
            self._launching.discard(run_id)
            self._launches.notify_all()

    def _launch_when_directory_free(
        self, run_id: str, scheduler: JobScheduler, coordinator: DirectoryExecutionCoordinator | None,
    ) -> None:
        store = self._stores[scheduler.session_id]
        lease: DirectoryLease | None = None
        try:
            if coordinator is not None and not run_leaves_files_alone(store, run_id, self.every_tool, self.mcp_manager):
                lease = coordinator.acquire(
                    self.workspace_dir, kind="automation", holder_id=run_id,
                    session_id=run_id, label=f"automation run {run_id}", cancel=self._stop,
                )
            if self._stop.is_set():
                return
            if self._launch(run_id, scheduler, lease):
                lease = None  # The worker now owns it.
        except DirectoryWaitCancelled:
            # Shutdown leaves the dispatched row for the next host.
            return
        except Exception as exc:
            self._launch_failed(run_id, scheduler, exc)
        finally:
            try:
                if lease is not None:
                    lease.release()
            finally:
                self._end_launch(run_id)

    def _launch(self, run_id: str, scheduler: JobScheduler, lease: DirectoryLease | None = None) -> bool:
        """Return whether a submitted worker took ownership of the lease."""
        store = self._stores[scheduler.session_id]
        mcp_tools = self.mcp_manager.start()
        if self._stop.is_set():
            return False
        launch = launch_job_run(
            run_id=run_id,
            execution=store,
            workspace_dir=self.workspace_dir,
            project_context=self.project_context,
            control_plane=self.control_plane,
            scheduler=scheduler,
            llm=self.llm,
            base_tools=(*self.base_tools, *mcp_tools),
            every_tool=(*self.every_tool, *mcp_tools),
            permission_service=self.permission_service,
            background_runtime=self.background,
            services=replace(
                self.services, durable_store=store, job_scheduler=scheduler,
            ),
            directory_coordinator=self._coordinator,
            directory_lease=lease,
        )
        return launch is not None

    def _launch_failed(self, run_id: str, scheduler: JobScheduler, exc: Exception) -> None:
        store = self._stores[scheduler.session_id]
        error = f"host launch failed: {exc}"
        try:
            if not store.fail_dispatch(run_id, owner_id=scheduler.host_id, error=error):
                run = store.get_run(run_id)
                if run.status != "running" or run.owner_id != scheduler.host_id:
                    return
                scheduler.finish_run(run_id, status="failed", error=error)
            scheduler.notify_changed()
        except Exception:
            logger.exception("could not record launch failure of %s", run_id)
        self._publish("AUTONOMY_ERROR", error)

    def _publish(self, event: str, payload: object) -> None:
        if self._on_event is not None:
            self._on_event(event, payload)

    def _forward_events(self) -> None:
        """Drain durable completion/error notifications; never retain them unbounded."""
        while True:
            event, payload = self.event_queue.get()
            if event == "__HOST_EXIT__":
                return
            if event == "SCHEDULE_NOTICES_DUE" and isinstance(payload, JobScheduler):
                payload.poll_notices()
                continue
            self._publish(event, payload)

    def snapshot(self) -> ApplicationHostSnapshot:
        with self._lock:
            return ApplicationHostSnapshot(
                project_dir=str(self.workspace_dir),
                source_session_ids=tuple(self._schedulers),
                state=self._state,
                scheduler_host_id=self._host_id,
                active_runs=self._active_runs(),
                runs_jobs=self._runs_jobs,
            )

    def run_history(self, run_id: str) -> dict[str, object]:
        """Read a durable Run without requiring its source Session to exist."""
        with self._lock:
            stores = tuple(self._stores.values())
        for store in stores:
            try:
                return store.run_history(run_id)
            except Exception:
                continue
        raise KeyError(run_id)

    def close(self, *, grace_seconds: float = 2.0) -> bool:
        self._stop.set()
        with self._lock:
            if self._state in {"closed", "closing"}:
                return self._state == "closed"
            self._state = "closing"
            schedulers = tuple(self._schedulers.values())
        for scheduler in schedulers:
            scheduler.close(timeout=grace_seconds)
        # A launcher can still be in an MCP handshake before the executor knows
        # about it. Keep the host lock and store alive through that handoff.
        with self._launches:
            ready = self._launches.wait_for(lambda: not self._launching, timeout=grace_seconds)
        if ready and self.background.shutdown(self.control_plane, grace_seconds=grace_seconds):
            self._finish_close()
            return True
        # Do not tear down the durable store beneath an unavoidable synchronous
        # model/tool call.  A watcher performs final cleanup only after its
        # worker leaves the executor.
        watcher = threading.Thread(
            target=self._wait_then_finish_close,
            name="wright-application-host-close",
            daemon=True,
        )
        watcher.start()
        return False

    def _wait_then_finish_close(self) -> None:
        with self._launches:
            self._launches.wait_for(lambda: not self._launching)
        self.background.shutdown(self.control_plane, grace_seconds=0)
        self.background.wait_for_idle()
        self._finish_close()

    def _finish_close(self) -> None:
        with self._lock:
            if self._state == "closed":
                return
        self.event_queue.put(("__HOST_EXIT__", None))
        thread = self._event_thread
        if thread is not None:
            thread.join(timeout=1)
        self.mcp_manager.shutdown()
        with self._lock:
            for store in self._stores.values():
                store.close()
            self._release_project_lock()
            self._state = "closed"
            self._closed.set()
