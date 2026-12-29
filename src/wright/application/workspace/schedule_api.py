"""Schedule operations for one project database.

Schedules belong to the project, so none of this needs an open session. The
process that runs the jobs of the directory reads the change from the database.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...domain.gateway.scheduling import SchedulingError
from ...domain.model.agent.control import AgentControlPlane
from ...domain.model.scheduling import PROJECT_SOURCE, TriggerSpec
from ..execution.identity import ExecutionKindMismatch, ExecutionNotFound, bind_identity
from ..scheduling.service import SchedulingService

# Opens the project's task store for one session id; the caller owns closing it.
OpenStore = Callable[[Path, str], Any]


class ScheduleApiError(ValueError):
    pass


def list_project_schedules(open_store: OpenStore, project_root: Path, *, limit: int = 100) -> list[dict[str, Any]]:
    """Without the deleted ones: a schedule that has run stays in the database for its history."""
    records: list[dict[str, Any]] = []
    cursor = None
    with _service(open_store, project_root) as service:
        while len(records) < limit:
            page = service.list_jobs(cursor=cursor)
            records += [record.to_dict() for record in page.records if record.status != "cancelled"]
            cursor = page.next_cursor
            if cursor is None:
                break
    return records[:limit]


def list_runs(open_store: OpenStore, project_root: Path, schedule_id: str) -> list[dict[str, Any]]:
    with _service(open_store, project_root) as service:
        return [record.to_dict() for record in service.list_runs(schedule_id).records]


@dataclass(frozen=True)
class LatestRuns:
    """What a schedule did last, the newest first."""

    job: dict[str, Any]
    runs: list[dict[str, Any]]
    # Those someone looked at, each with how many of its calls were refused.
    seen: dict[str, int]


def latest_runs(open_store: OpenStore, project_root: Path, *, limit: int) -> list[LatestRuns]:
    """Every schedule that has run."""
    # A reminder has nothing to look at, and what goes on in a conversation is read there.
    jobs = [job for job in list_project_schedules(open_store, project_root) if job["action"] == "new"]
    store = open_store(project_root, PROJECT_SOURCE)
    try:
        found = [
            LatestRuns(job, [run.to_dict() for run in store.list_runs(job["id"], limit=limit).records], store.seen_runs(job["id"]))
            for job in jobs
        ]
    finally:
        store.close()
    return [item for item in found if item.runs]


def mark_run_seen(open_store: OpenStore, project_root: Path, run_id: str, refused: int) -> None:
    with _service(open_store, project_root) as service:
        if not service.get_run(run_id).terminal:
            return
    store = open_store(project_root, PROJECT_SOURCE)
    try:
        store.mark_run_seen(run_id, refused)
    finally:
        store.close()


def runs_beside(
    open_store: OpenStore, project_root: Path, run_id: str, *, limit: int,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The schedule of a run, also a deleted one, and its runs with this one among them, the newest first."""
    with _service(open_store, project_root) as service:
        run = service.get_run(run_id)
        job = service.get_job(run.job_id).to_dict()
    store = open_store(project_root, PROJECT_SOURCE)
    try:
        runs = [item.to_dict() for item in store.list_runs(run.job_id, limit=limit).records]
    finally:
        store.close()
    return job, runs if any(item["id"] == run_id for item in runs) else [*runs, run.to_dict()]


def run_schedule(open_store: OpenStore, project_root: Path, run_id: str) -> str | None:
    """The id of the schedule that a run was of, None when that is deleted."""
    with _service(open_store, project_root) as service:
        job = service.get_job(service.get_run(run_id).job_id)
        return None if job.status == "cancelled" else job.id


def create_schedule(
    open_store: OpenStore, project_root: Path, *, name: str, prompt: str, trigger: dict[str, Any],
    recovery_policy: str | None = None, max_retries: int | None = None, retry_delay_seconds: float | None = None,
    work: str | None = None, action: str = "new",
) -> dict[str, Any]:
    with _service(open_store, project_root) as service:
        return service.create_job(
            name=name,
            prompt=prompt,
            trigger=TriggerSpec.from_dict(trigger),
            recovery_policy=recovery_policy or "manual",
            max_retries=max_retries or 0,
            retry_delay_seconds=30 if retry_delay_seconds is None else retry_delay_seconds,
            run_config={"work": work} if work else None,
            action=action,
        ).to_dict()


def project_action(
    open_store: OpenStore,
    project_root: Path,
    schedule_id: str,
    action: str,
    **fields: Any,
) -> dict[str, Any]:
    with _service(open_store, project_root) as service:
        if action == "pause":
            return service.pause_job(schedule_id).job.to_dict()
        if action == "resume":
            return service.resume_job(schedule_id).job.to_dict()
        if action == "run":
            return service.run_job_now(schedule_id).to_dict()
        if action == "delete":
            return service.delete_job(
                schedule_id,
                confirm=bool(fields.get("confirm")),
                reason="deleted from workspace",
            )
        if action == "update":
            trigger = fields.get("trigger")
            return service.update_job(
                schedule_id,
                name=fields.get("name"),
                prompt=fields.get("prompt"),
                trigger=None if trigger is None else TriggerSpec.from_dict(trigger),
                recovery_policy=fields.get("recovery_policy"),
                max_retries=fields.get("max_retries"),
                retry_delay_seconds=fields.get("retry_delay_seconds"),
                work=fields.get("work"),
                action=fields.get("new_action"),
            ).job.to_dict()
        raise ScheduleApiError("unsupported schedule action")


class _NoSession:
    """The other owners of ids, for a lookup outside every conversation."""

    control_plane = AgentControlPlane()

    @staticmethod
    def get_command(_identifier: str) -> None:
        return None


@contextmanager
def _service(open_store: OpenStore, project_root: Path) -> Iterator[SchedulingService]:
    store = open_store(project_root, PROJECT_SOURCE)
    try:
        yield SchedulingService(store, store, bind_identity(_NoSession(), store))
    except (ExecutionNotFound, ExecutionKindMismatch, SchedulingError, TypeError, ValueError) as exc:
        raise ScheduleApiError(str(exc)) from exc
    finally:
        store.close()


__all__ = [
    "PROJECT_SOURCE",
    "ScheduleApiError",
    "create_schedule",
    "latest_runs",
    "list_project_schedules",
    "list_runs",
    "mark_run_seen",
    "project_action",
    "run_schedule",
    "runs_beside",
]
