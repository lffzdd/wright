"""What goes on in the conversation by the clock: the schedules made with ``/loop`` or by the agent.

They are kept with the other schedules of the project. This gives them their turn while the conversation
is open here; what came due while it was closed or busy is made up for once.
"""

from __future__ import annotations

import math
import queue
import threading
from collections.abc import Callable
from typing import Any, Literal

from ...common.errors import coded
from ...core.logger import get_logger
from ...domain.gateway.scheduling import (
    ConversationJobs,
    JobNotFoundError,
    SchedulingError,
)
from ...domain.model.scheduling import (
    HERE_DAYS,
    MAX_HERE_JOBS,
    MIN_HERE_SECONDS,
    JobDefinition,
    JobRun,
    TriggerSpec,
)

logger = get_logger(__name__)

_POLL_SECONDS = 0.5
MAX_NAME_CHARS = 200
MAX_PROMPT_CHARS = 4_000

LoopCommand = Literal["create", "list", "stop"]


class LoopError(ValueError):
    pass


class SessionLoops:
    """One polling thread, never the Agent: it only queues ``LOOP_DUE`` for the thread that runs turns."""

    def __init__(
        self,
        jobs: ConversationJobs,
        event_queue: queue.Queue[tuple[str, object]],
        agent_idle: threading.Event,
        *,
        stop_turn: Callable[[], None] = lambda: None,
        poll_interval: float = _POLL_SECONDS,
    ) -> None:
        self._jobs = jobs
        self.event_queue = event_queue
        self._agent_idle = agent_idle
        self._stop_turn = stop_turn
        self._poll_interval = poll_interval
        self._lock = threading.Lock()
        self._queued: set[str] = set()
        self._working = ""
        self._closed = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        with self._lock:
            if self._thread is not None or self._closed.is_set():
                return
            self._jobs.recover_here()
            self._thread = threading.Thread(target=self._run, name="wright-session-loop", daemon=True)
            self._thread.start()

    def close(self, *, timeout: float = 2.0) -> None:
        self._closed.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)

    def create(self, *, prompt: str, interval_seconds: float) -> JobDefinition:
        prompt = prompt.strip()
        if not prompt or len(prompt) > MAX_PROMPT_CHARS:
            raise LoopError(f"prompt must have 1 to {MAX_PROMPT_CHARS} chars")
        interval = _finite_number(interval_seconds, "interval")
        if interval < MIN_HERE_SECONDS:
            raise coded(
                LoopError(f"interval must be >= {MIN_HERE_SECONDS:g} seconds (got {interval:g})"),
                "notice.loop_too_short", interval=short_interval(MIN_HERE_SECONDS),
            )
        if len(self._jobs.jobs_here()) >= MAX_HERE_JOBS:
            raise coded(
                LoopError(f"at most {MAX_HERE_JOBS} schedules can go on in one conversation"),
                "notice.loop_too_many", count=MAX_HERE_JOBS,
            )
        return self._jobs.create_job(
            name=prompt[:80], prompt=prompt, trigger=TriggerSpec("interval", every_seconds=interval), action="here",
        )

    def list_loops(self) -> list[JobDefinition]:
        return self._jobs.jobs_here()

    def times_run(self, job_id: str) -> int:
        return self._jobs.count_runs(job_id)

    def stop(self, job_id: str) -> JobDefinition:
        if all(job.id != job_id for job in self._jobs.jobs_here()):
            raise coded(LoopError(f"unknown loop_id: {job_id}"), "notice.loop_unknown", loop_id=job_id)
        return self._jobs.cancel_job(job_id, "stopped in the conversation").job

    def begin(self, run_id: str) -> JobRun | None:
        """Take the run for the turn that starts now; None when it was cancelled meanwhile."""
        run = self._jobs.start_here(run_id)
        with self._lock:
            self._queued.discard(run_id)
            self._working = run_id if run is not None else ""
        return run

    def finish(self, run_id: str, *, status: str, result: str = "", error: str = "", used_tools: bool = False) -> None:
        with self._lock:
            self._working = ""
        self._jobs.finish_here(run_id, status=status, result=result, error=error, used_tools=used_tools)

    def runtime_event(self, run: JobRun) -> dict[str, Any]:
        """What the agent is told when its turn comes."""
        return {
            "type": "loop_due",
            "loop": {
                "id": run.job_id,
                "name": run.job_name[:MAX_NAME_CHARS],
                "prompt": run.prompt[:MAX_PROMPT_CHARS],
                "tick": self._jobs.count_runs(run.job_id),
                **self._cause(run),
            },
        }

    @staticmethod
    def _cause(run: JobRun) -> dict[str, Any]:
        if run.trigger_payload.get("last"):
            return {"last": f"It ran for {HERE_DAYS} days and has ended with this. Say so, and that it can be set up again."}
        if run.trigger_type in {"file_change", "web_change", "event"}:
            return {"trigger": run.trigger_type, "trigger_payload": run.trigger_payload}
        return {}

    def _run(self) -> None:
        while not self._closed.wait(self._poll_interval):
            try:
                if self._jobs.closed:
                    return
                self._look()
            except (SchedulingError, OSError) as exc:
                if self._closed.is_set() or self._jobs.closed:
                    return
                logger.warning("schedules of the conversation could not be read: %s", exc)
            except Exception:
                logger.warning("schedules of the conversation could not be read", exc_info=True)

    def _look(self) -> None:
        with self._lock:
            working = self._working
        if working:
            try:
                if self._jobs.is_cancel_requested(working):
                    self._stop_turn()
            except JobNotFoundError:
                pass
        if not self._agent_idle.is_set():
            return
        for run_id in self._jobs.due_here():
            with self._lock:
                if run_id in self._queued:
                    continue
                self._queued.add(run_id)
            self.event_queue.put(("LOOP_DUE", run_id))


def parse_loop_command(value: str) -> tuple[LoopCommand, Any]:
    """Parse `/loop ...` into ('list', None) | ('stop', id) | ('create', (interval, prompt))."""
    usage = coded(
        ValueError("Usage: /loop <interval> <prompt>  |  /loop list  |  /loop stop <id>"), "notice.loop_usage",
    )
    parts = value.strip().split(maxsplit=2)
    if len(parts) < 2:
        return "list", None
    verb = parts[1].lower()
    if verb == "list":
        if len(parts) != 2:
            raise usage
        return "list", None
    if verb == "stop":
        if len(parts) < 3 or not parts[2].strip():
            raise coded(ValueError("Usage: /loop stop <id>"), "notice.loop_usage")
        return "stop", parts[2].strip().split()[0]
    if len(parts) < 3 or not parts[2].strip():
        raise usage
    return "create", (parse_interval(parts[1]), parts[2].strip())


def short_interval(seconds: float) -> str:
    """``300`` as ``5m``, the way it is typed."""
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= size and seconds % size == 0:
            return f"{seconds / size:g}{unit}"
    return f"{seconds:g}s"


def _bad_interval(token: str) -> ValueError:
    return coded(
        ValueError("interval must be a duration such as 30s, 5m, 2h, or 10"), "notice.loop_interval", given=token,
    )


def parse_interval(token: str) -> float:
    raw = str(token).strip().lower()
    if not raw:
        raise _bad_interval(token)
    unit = 1.0
    if raw[-1] in {"s", "m", "h", "d"} and len(raw) > 1 and raw[-2].isdigit():
        unit = {"s": 1.0, "m": 60.0, "h": 3600.0, "d": 86400.0}[raw[-1]]
        raw = raw[:-1]
    try:
        value = float(raw)
    except ValueError as exc:
        raise _bad_interval(token) from exc
    return _finite_number(value * unit, "interval")


def _finite_number(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise LoopError(f"{field} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise LoopError(f"{field} must be a finite number")
    if number <= 0:
        raise LoopError(f"{field} must be > 0")
    return number
