"""What the works did lately: the last run of each schedule in a project, and this month's tokens."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from ...domain.model.session.errors import CheckpointError
from ...domain.model.work import DEFAULT_WORK
from ..workspace.schedule_api import latest_runs
from .settings import usage_ledger
from .stores import open_autonomy_store, project_checkpoints, run_conversations


def recent_of_works(project_root: Path) -> dict[str, Any]:
    """``tokens`` are those of all projects, as on the usage page. ``schedules`` without a run yet are left out."""
    schedules = [
        {
            "id": job["id"], "name": job["name"], "work": str(job["run_config"].get("work") or DEFAULT_WORK),
            "run": {
                "id": run["id"], "status": run["status"], "error": run["error"],
                "at": run["ended_at"] or run["started_at"] or run["created_at"],
                **_kept(project_root, run),
            },
        }
        for job, run in latest_runs(open_autonomy_store, project_root)
    ]
    return {"tokens": usage_ledger().month_by_work(), "schedules": schedules}


def _kept(project_root: Path, run: dict[str, Any]) -> dict[str, Any]:
    """Whether its conversation can be opened, and how many calls in it were refused."""
    if run["ended_at"] is None:
        return {"openable": False, "refused": 0}
    if project_checkpoints(project_root).exists(run["id"]):
        # Opened, and so a conversation of its own, where one sees what was refused.
        return {"openable": True, "refused": 0}
    if not run_conversations(project_root).exists(run["id"]):
        return {"openable": False, "refused": 0}
    return {"openable": True, "refused": _refused(project_root, run["id"])}


# The conversation of a run that has ended does not change.
@lru_cache(maxsize=256)
def _refused(project_root: Path, run_id: str) -> int:
    try:
        session = run_conversations(project_root).load(run_id)
    except CheckpointError:
        return 0
    return sum(_was_refused(record.result) for record in session.tool_executions.values())


def _was_refused(result: Any) -> bool:
    """By a permission, or by the sandbox while the command ran."""
    data = getattr(result, "data", None)
    if not isinstance(data, dict):
        return False
    if data.get("sandbox_denial") or data.get("network_denials"):
        return True
    permission = data.get("permission")
    return isinstance(permission, dict) and permission.get("decision") != "allow"


__all__ = ["recent_of_works"]
