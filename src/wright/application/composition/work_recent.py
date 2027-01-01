"""What the works did lately: the last run of each schedule in a project, and this month's tokens."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from ...domain.model.session.errors import CheckpointError
from ...domain.model.work import DEFAULT_WORK
from ...domain.prompt import question_in
from ..workspace import schedule_api
from ..workspace.schedule_api import LatestRuns, latest_runs, mark_run_seen
from .run_refusals import was_refused
from .settings import usage_ledger
from .stores import open_autonomy_store, project_checkpoints, run_conversations

# How far back a row of failures is followed.
_FOLLOWED = 50
# So many runs of a schedule are offered beside the one on screen.
_BESIDE = 30


def recent_of_works(project_root: Path) -> dict[str, Any]:
    """``tokens`` are those of all projects, as on the usage page. ``schedules`` without a run yet are left out."""
    schedules = []
    for item in latest_runs(open_autonomy_store, project_root, limit=_FOLLOWED):
        run = item.runs[0]
        schedules.append({
            "id": item.job["id"], "name": item.job["name"],
            "work": str(item.job["run_config"].get("work") or DEFAULT_WORK),
            "run": {
                "id": run["id"], "status": run["status"], "error": run["error"],
                "at": run["ended_at"] or run["started_at"] or run["created_at"],
                **_kept(project_root, run, item.seen), "question": question_of(project_root, run),
            },
            "news": _news(project_root, item),
        })
    return {"tokens": usage_ledger().month_by_work(), "schedules": schedules}


def runs_beside(project_root: Path, run_id: str) -> dict[str, Any]:
    """The schedule of a run and how its runs went, the newest first. Raises ScheduleApiError when there is no such run."""
    job, runs = schedule_api.runs_beside(open_autonomy_store, project_root, run_id, limit=_BESIDE)
    return {
        "schedule": job["id"], "name": job["name"], "work": str(job["run_config"].get("work") or DEFAULT_WORK),
        "runs": [{
            "id": run["id"], "status": run["status"], "at": run["started_at"] or run["created_at"],
            **_kept(project_root, run, {}), "question": question_of(project_root, run),
        } for run in runs],
    }


def see_run(project_root: Path, run_id: str) -> None:
    """Someone looks at a run, so it is no news any more. Raises ScheduleApiError when there is none."""
    kept = run_conversations(project_root).exists(run_id)
    mark_run_seen(open_autonomy_store, project_root, run_id, _refused(project_root, run_id) if kept else 0)


def question_of(project_root: Path, run: dict[str, Any]) -> str:
    """What a run could not go on without. Once it is a conversation, that is where it is answered."""
    question = question_in(str(run.get("result") or "")) if run["status"] == "completed" else ""
    return "" if question and project_checkpoints(project_root).exists(run["id"]) else question


def _news(project_root: Path, item: LatestRuns) -> dict[str, Any] | None:
    """What nobody has looked at yet of how the schedule went last.

    A schedule that goes wrong again and again is news once: having looked at one of these runs is enough until one
    goes well. What went wrong before a run that went well is no news either.
    """
    ended = [run for run in item.runs if run["ended_at"] is not None and run["status"] != "cancelled"]
    news: dict[str, Any] | None = None
    for run in ended:
        kept = _kept(project_root, run, item.seen)
        failed = run["status"] in {"failed", "unknown"}
        question = question_of(project_root, run)
        kind = "failed" if failed else "refused" if kept["refused"] else "asks" if question else "done"
        if news is not None and kind == "done":
            break
        if run["id"] in item.seen or kept["opened"]:
            return None
        if news is None:
            news = {
                "kind": kind, "run_id": run["id"], "openable": kept["openable"], "error": run["error"],
                "refused": kept["refused"], "count": 0, "question": question,
            }
            if kind == "done":
                return news
        news["count"] += 1
    return news


def _kept(project_root: Path, run: dict[str, Any], seen: dict[str, int]) -> dict[str, Any]:
    """Whether its conversation can be opened, or was, and how many calls in it were refused."""
    refused = seen.get(run["id"], 0)
    if run["ended_at"] is None:
        return {"openable": False, "opened": False, "refused": 0}
    if project_checkpoints(project_root).exists(run["id"]):
        return {"openable": True, "opened": True, "refused": refused}
    if not run_conversations(project_root).exists(run["id"]):
        return {"openable": False, "opened": False, "refused": refused}
    return {"openable": True, "opened": False, "refused": refused or _refused(project_root, run["id"])}


# The conversation of a run that has ended does not change.
@lru_cache(maxsize=256)
def _refused(project_root: Path, run_id: str) -> int:
    try:
        session = run_conversations(project_root).load(run_id)
    except CheckpointError:
        return 0
    return sum(was_refused(record.result) for record in session.tool_executions.values())


__all__ = ["question_of", "recent_of_works", "runs_beside", "see_run"]
