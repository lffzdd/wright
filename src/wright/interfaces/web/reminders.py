"""The reminders of every project for whoever can be reached: the page, a phone, the desktop app."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ...application.composition.stores import open_autonomy_store
from ...application.workspace.reminder_api import (
    ReminderProject,
    announce,
    answer,
    waiting,
)
from ...core.paths import task_db_path
from ...domain.gateway.scheduling import ReminderSource, SchedulingError
from ...domain.model.scheduling import PROJECT_SOURCE
from ..i18n import t
from .runtime_manager import RuntimeManager

# Later than this it says when it was meant for.
_LATE_SECONDS = 300


class ReminderAnswer(BaseModel):
    # The time it was shown for, so that an old page does not answer the next time.
    told_at: float | None = None
    # Epoch seconds to be told again; without it the person knows.
    again_at: float | None = Field(default=None, gt=0)


def create_reminder_router(manager: RuntimeManager, require: Callable[[Request], None]) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.get("/reminders")
    def reminders(request: Request) -> list[dict[str, Any]]:
        require(request)
        return waiting(_open, projects_of(manager))

    @router.post("/reminders/{project_id}/{run_id}")
    def answer_reminder(project_id: str, run_id: str, body: ReminderAnswer, request: Request) -> dict[str, Any]:
        require(request)
        project = next((item for item in projects_of(manager) if item.project_id == project_id), None)
        if project is None:
            raise HTTPException(status_code=404, detail="unknown project")
        try:
            return {"answered": answer(_open, project.root, run_id, told_at=body.told_at, again_at=body.again_at)}
        except SchedulingError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return router


def reminder_notices(manager: RuntimeManager, channel: str) -> list[dict[str, Any]]:
    """The reminders ``channel`` was not given yet, as the notifications of a phone or the desktop app."""
    return [_notice(row) for row in announce(_open, projects_of(manager), channel)]


def projects_of(manager: RuntimeManager) -> list[ReminderProject]:
    return [
        ReminderProject(str(item["project_id"]), str(item.get("name") or ""), Path(str(item["root"])))
        for item in manager.workspaces()["projects"] if item.get("exists") is not False
    ]


def _open(root: Path) -> ReminderSource | None:
    return open_autonomy_store(root, PROJECT_SOURCE) if task_db_path(root).exists() else None


def _notice(row: dict[str, Any]) -> dict[str, Any]:
    due = datetime.fromtimestamp(row["due_at"])
    when = f"{due:%H:%M}" if due.date() == datetime.now().date() else f"{due:%Y-%m-%d %H:%M}"
    late = time.time() - row["due_at"] > _LATE_SECONDS
    session = "" if row["session_id"] == PROJECT_SOURCE else row["session_id"]
    return {
        "title": f"⏰ {' '.join(row['text'].split())[:80]}",
        "body": t("remote.notice.reminder_late" if late else "remote.notice.reminder", when=when, project=row["project"]),
        "session": session, "tag": row["run_id"],
    }


__all__ = ["create_reminder_router", "projects_of", "reminder_notices"]
