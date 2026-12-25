"""Polling scheduler that materializes triggers and dispatches one root run."""

from __future__ import annotations

import json
import queue
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import uuid4

from ...domain.gateway.scheduling import JobDispatch, SchedulingError
from ...domain.model.scheduling import JobDefinition, JobRun
from .triggers import probe_public_web_page


class JobScheduler:
    """Owns trigger polling, never Agent/session mutation.

    The scheduler writes durable state through :class:`JobDispatch` and puts
    ``DURABLE_RUN_DUE`` into the root event queue. Only the REPL thread
    constructs the isolated session; workers then run it.
    """

    def __init__(
        self,
        dispatch: JobDispatch,
        event_queue: queue.Queue[tuple[str, object]],
        *,
        poll_interval: float = 0.5,
        web_probe: Callable[[str], dict[str, Any]] | None = None,
        # Default 1: concurrent job runs share one workspace and would race on
        # the same files/shell. Raise this only with git worktree isolation.
        max_inflight: int = 1,
        dispatch_run: Callable[[str], None] | None = None,
        claim_run: Callable[[], JobRun | None] | None = None,
        host_id: str | None = None,
    ) -> None:
        if poll_interval <= 0:
            raise ValueError("poll_interval must be > 0")
        if max_inflight < 1:
            raise ValueError("max_inflight must be >= 1")
        self._dispatch = dispatch
        self.event_queue = event_queue
        self.poll_interval = float(poll_interval)
        self.web_probe = web_probe or probe_public_web_page
        self.max_inflight = int(max_inflight)
        self.host_id = host_id or f"host_{uuid4().hex}"
        self._dispatch_run = dispatch_run
        self._claim_run = claim_run
        self._wake = threading.Event()
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._web_executor: ThreadPoolExecutor | None = None
        self._web_inflight: set[str] = set()
        self._closed = False
        self._runs_jobs = False
        self._notice_polls: dict[str, Callable[[], None]] = {}
        self._next_notice_poll = 0.0
        self._notice_pending = False

    @property
    def session_id(self) -> str:
        return self._dispatch.session_id

    def start(self, *, run_jobs: bool = True) -> None:
        """Start polling. Without ``run_jobs`` only notices are delivered.

        That is the case while another process runs the jobs of this directory.
        Its running rows are then not crash leftovers, so nothing is recovered
        until ``run_jobs`` is called.
        """
        with self._lock:
            if self._thread is not None:
                return
            if run_jobs:
                self.run_jobs()
            self._thread = threading.Thread(
                target=self._run,
                name="wright-job-scheduler",
                daemon=True,
            )
            self._thread.start()

    def run_jobs(self) -> None:
        """Recover what a stopped process left behind, then trigger and claim jobs from here."""
        with self._lock:
            if self._runs_jobs or self._closed:
                return
            self._dispatch.recover_interrupted()
            self._web_executor = ThreadPoolExecutor(
                max_workers=4,
                thread_name_prefix="wright-scheduling-web",
            )
            self._runs_jobs = True
        self._wake.set()

    def close(self, *, timeout: float = 6.0) -> None:
        executor: ThreadPoolExecutor | None = None
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._notice_polls.clear()
            thread = self._thread
            executor = self._web_executor
            self._web_executor = None
        self._wake.set()
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)
        if thread is not None:
            thread.join(timeout=timeout)

    def subscribe_notices(self, poll: Callable[[], None]) -> Callable[[], None]:
        """Schedule lightweight UI notices independently of durable Agent jobs."""
        key = uuid4().hex
        with self._lock:
            self._notice_polls[key] = poll
            self._next_notice_poll = 0.0
        self._wake.set()

        def unsubscribe() -> None:
            with self._lock:
                self._notice_polls.pop(key, None)

        return unsubscribe

    def _queue_notices(self) -> None:
        with self._lock:
            now = time.monotonic()
            if not self._notice_polls or self._notice_pending or now < self._next_notice_poll:
                return
            self._next_notice_poll = now + 5
            self._notice_pending = True
            self.event_queue.put(("SCHEDULE_NOTICES_DUE", self))

    def poll_notices(self) -> None:
        """Run on the host event thread, never blocking job dispatch on a UI."""
        with self._lock:
            polls = tuple(self._notice_polls.values())
            self._notice_pending = False
        for poll in polls:
            try:
                poll()
            except Exception as exc:
                self.event_queue.put(("AUTONOMY_ERROR", f"notice poll failed: {type(exc).__name__}"))

    def notify_changed(self) -> None:
        self._wake.set()

    def emit_event(self, name: str, payload: dict[str, Any] | None = None) -> int:
        event_id = self._dispatch.emit_event(name, payload)
        self.notify_changed()
        return event_id

    def claim_next_run(self) -> JobRun | None:
        return self._dispatch.claim_next_run(owner_id=self.host_id)

    def count_active_runs(self) -> int:
        return self._dispatch.count_active_runs()

    def has_active_job(self) -> bool:
        return self._dispatch.has_active_job()

    def finish_run(
        self,
        run_id: str,
        *,
        status: str,
        result: str = "",
        error: str = "",
    ) -> JobRun:
        try:
            return self._dispatch.finish_run(
                run_id,
                status=status,
                result=result,
                error=error,
                owner_id=self.host_id,
            )
        finally:
            self.notify_changed()

    def runtime_event(self, run_id: str) -> dict[str, Any]:
        run = self._dispatch.get_run(run_id)
        trigger_payload: dict[str, Any] = run.trigger_payload
        encoded_payload = json.dumps(
            trigger_payload, ensure_ascii=False, default=repr
        )
        if len(encoded_payload) > 2_000:
            trigger_payload = {
                "truncated": True,
                "preview": encoded_payload[:2_000],
            }
        return {
            "type": "durable_task_due",
            "task": {
                "id": run.id,
                "kind": "durable",
                "schedule_id": run.job_id,
                "name": run.job_name[:200],
                "prompt": run.prompt[:4_000],
                "trigger_type": run.trigger_type,
                "trigger_payload": trigger_payload,
                "attempt": run.attempt,
                "max_retries": run.max_retries,
            },
        }

    def _run(self) -> None:
        while True:
            self._wake.clear()
            with self._lock:
                if self._closed:
                    return
            try:
                if self._dispatch.closed:
                    return
                self._queue_notices()
                if self._runs_jobs:
                    self._dispatch.materialize_due()
                    self._poll_web_changes()
                if not self._runs_jobs:
                    run = None
                elif self._claim_run is not None:
                    run = self._claim_run()
                elif self._dispatch.count_active_runs() < self.max_inflight:
                    run = self._dispatch.claim_next_run(owner_id=self.host_id)
                else:
                    run = None
                if run is not None:
                    with self._lock:
                        if self._closed:
                            return
                    if self._dispatch_run is not None:
                        # A failure before worker start leaves a dispatched
                        # row that recovery can safely requeue.
                        self._dispatch_run(run.id)
                    else:
                        self.event_queue.put(("DURABLE_RUN_DUE", run.id))
            except Exception as exc:
                if self._closed or self._dispatch.closed:
                    return
                # Scheduler failures must be observable but cannot kill the
                # input/Agent loop. The root thread decides how to render them.
                self.event_queue.put((
                    "AUTONOMY_ERROR",
                    f"{type(exc).__name__}: {exc}",
                ))
            self._wake.wait(timeout=self.poll_interval)

    def _poll_web_changes(self) -> None:
        executor = self._web_executor
        if executor is None or self._closed:
            return
        for job in self._dispatch.list_due_web_probes():
            with self._lock:
                if self._closed:
                    return
                if job.id in self._web_inflight:
                    continue
                self._web_inflight.add(job.id)
            try:
                executor.submit(self._probe_web, job)
            except RuntimeError:
                with self._lock:
                    self._web_inflight.discard(job.id)
                return

    def _probe_web(self, job: JobDefinition) -> None:
        try:
            if self._closed or self._dispatch.closed:
                return
            snapshot = self.web_probe(job.trigger.url)
            if self._closed or self._dispatch.closed:
                return
            self._dispatch.record_web_probe(job.id, snapshot)
            self.notify_changed()
        except Exception as exc:
            if self._closed or self._dispatch.closed:
                return
            try:
                self._dispatch.defer_web_probe(
                    job.id, f"{type(exc).__name__}: {exc}"
                )
            except SchedulingError:
                return
            self.event_queue.put((
                "AUTONOMY_ERROR",
                (f"web trigger {job.id} probe failed: "
                f"{type(exc).__name__}: {exc}"),
            ))
        finally:
            with self._lock:
                self._web_inflight.discard(job.id)
