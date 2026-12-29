"""Schedule operations for one project database.

Schedules belong to the project, so none of this needs an open session. The
process that runs the jobs of the directory reads the change from the database.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from ...domain.gateway.scheduling import SchedulingError
from ...domain.model.agent.control import AgentControlPlane
from ...domain.model.scheduling import TriggerSpec
from ..execution.identity import ExecutionKindMismatch, ExecutionNotFound, bind_identity
from ..scheduling.service import SchedulingService

# Opens the project's task store for one session id; the caller owns closing it.
OpenStore = Callable[[Path, str], Any]
# The source session of what is defined here, outside every conversation.
PROJECT_SOURCE = "project"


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


def latest_runs(open_store: OpenStore, project_root: Path) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Every schedule that has run, with its newest run."""
    found = []
    jobs = list_project_schedules(open_store, project_root)
    with _service(open_store, project_root) as service:
        for job in jobs:
            for run in service.list_runs(job["id"], limit=1).records:
                found.append((job, run.to_dict()))
    return found


def create_schedule(
    open_store: OpenStore, project_root: Path, *, name: str, prompt: str, trigger: dict[str, Any],
    recovery_policy: str | None = None, max_retries: int | None = None, retry_delay_seconds: float | None = None,
    work: str | None = None,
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
    "project_action",
]
