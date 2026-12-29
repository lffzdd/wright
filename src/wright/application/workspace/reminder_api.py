"""The reminders of every listed project, for a page, a phone and the desktop app.

They stay due until someone answers one, so that it does not matter which project or conversation is on screen.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...core.logger import get_logger
from ...domain.gateway.scheduling import (
    JobNotFoundError,
    ReminderSource,
    SchedulingError,
)
from ...domain.model.scheduling import JobRun

logger = get_logger(__name__)

# Opens the task store of a project, None when it has none. The caller owns closing it.
OpenReminders = Callable[[Path], ReminderSource | None]


@dataclass(frozen=True)
class ReminderProject:
    project_id: str
    name: str
    root: Path


def waiting(open_store: OpenReminders, projects: Iterable[ReminderProject]) -> list[dict[str, Any]]:
    """What is due and not answered, the oldest first."""
    found = _each(open_store, projects, lambda store: store.waiting_reminders())
    return sorted((_view(project, run) for project, run in found), key=lambda row: row["due_at"])


def announce(open_store: OpenReminders, projects: Iterable[ReminderProject], channel: str) -> list[dict[str, Any]]:
    """What ``channel`` was not told yet."""
    return [_view(project, run) for project, run in _each(open_store, projects, lambda store: store.announce_reminders(channel))]


def answer(
    open_store: OpenReminders, root: Path, run_id: str, *, told_at: float | None = None, again_at: float | None = None,
) -> bool:
    if again_at is not None and again_at <= time.time():
        raise ValueError("again_at must be in the future")
    store = open_store(root)
    if store is None:
        raise JobNotFoundError(run_id)
    try:
        return store.answer_reminder(run_id, told_at=told_at, again_at=again_at)
    finally:
        store.close()


def _each(
    open_store: OpenReminders, projects: Iterable[ReminderProject], read: Callable[[ReminderSource], list[JobRun]],
) -> list[tuple[ReminderProject, JobRun]]:
    found = []
    for project in projects:
        try:
            store = open_store(project.root)
            if store is None:
                continue
            try:
                found += [(project, run) for run in read(store)]
            finally:
                store.close()
        except (SchedulingError, sqlite3.Error, OSError) as exc:
            logger.warning("the reminders of %s could not be read: %s", project.root, exc)
    return found


def _view(project: ReminderProject, run: JobRun) -> dict[str, Any]:
    return {
        "run_id": run.id,
        "schedule_id": run.job_id,
        "project_id": project.project_id,
        "project": project.name,
        "session_id": run.session_id,
        "text": run.prompt,
        # When it was meant for; "again at" moves only the time it is told.
        "due_at": float(run.trigger_payload.get("scheduled_for") or run.scheduled_for),
        "told_at": run.scheduled_for,
    }


__all__ = ["ReminderProject", "announce", "answer", "waiting"]
