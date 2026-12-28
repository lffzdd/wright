"""HTTP adapter for the questions kept for a work."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ...application.composition.work_checks import (
    MAX_CHECK_CHARS,
    WorkChecks,
    answer_of,
    made_of,
)
from ...domain.model.work import WorkError
from .check_runs import CheckRuns
from .errors import error_detail
from .runtime_manager import RuntimeManager, RuntimeManagerError


class KeepRequest(BaseModel):
    prompt: str = Field(max_length=MAX_CHECK_CHARS)
    # The conversation on the workbench it comes from, with the answer given there.
    session_id: str = Field(default="", max_length=200)
    answer: str = Field(default="", max_length=200_000)
    tokens: int | None = Field(default=None, ge=0)


class RunRequest(BaseModel):
    project_id: str = Field(default="", max_length=200)
    # None of them is all.
    ids: list[str] = Field(default=[], max_length=100)


def add_check_routes(router: APIRouter, auth: Any, manager: RuntimeManager) -> None:
    runs = CheckRuns()

    def view(work_id: str, project_id: str) -> dict[str, Any]:
        states = runs.states(work_id)
        checks = WorkChecks().list(work_id)
        root = manager.sessions_of(project_id).project_root if checks else None
        return {
            "made": made_of(work_id, root) if checks else None, "project": root.name if root else "",
            "checks": [{**item, "state": states.get(item["id"], "")} for item in checks],
        }

    def answer(work_id: str, project_id: str, change: Callable[[], object] = lambda: None) -> dict[str, Any]:
        try:
            change()
            return view(work_id, project_id)
        except (WorkError, RuntimeManagerError, OSError) as exc:
            raise HTTPException(status_code=400, detail=error_detail(exc)) from exc

    @router.get("/works/{work_id}/checks")
    def checks(work_id: str, project_id: str = "", _: None = auth) -> dict[str, Any]:
        return answer(work_id, project_id)

    @router.post("/works/{work_id}/checks")
    def keep(work_id: str, body: KeepRequest, project_id: str = "", _: None = auth) -> dict[str, Any]:
        def add() -> None:
            given = None
            if body.answer and body.session_id:
                state = manager.get(body.session_id).runtime.session_state
                directory = manager.sessions_of(project_id)
                given = answer_of(
                    body.answer, made_of(work_id, directory.project_root, state.work), tokens=body.tokens, seconds=None,
                    model=state.model_name, refused=[], project=directory.project_root.name,
                )
            WorkChecks().keep(work_id, body.prompt, given)

        return answer(work_id, project_id, add)

    @router.post("/works/{work_id}/checks/run")
    def run(work_id: str, body: RunRequest, _: None = auth) -> dict[str, Any]:
        return answer(
            work_id, body.project_id, lambda: runs.start(work_id, body.ids, manager.sessions_of(body.project_id)),
        )

    @router.post("/works/{work_id}/checks/stop")
    def stop(work_id: str, project_id: str = "", _: None = auth) -> dict[str, Any]:
        return answer(work_id, project_id, lambda: runs.stop(work_id))

    @router.post("/works/{work_id}/checks/{check_id}/accept")
    def accept(work_id: str, check_id: str, project_id: str = "", _: None = auth) -> dict[str, Any]:
        return answer(work_id, project_id, lambda: WorkChecks().accept(work_id, check_id))

    @router.delete("/works/{work_id}/checks/{check_id}")
    def remove(work_id: str, check_id: str, project_id: str = "", _: None = auth) -> dict[str, Any]:
        return answer(work_id, project_id, lambda: WorkChecks().remove(work_id, check_id))


__all__ = ["add_check_routes"]
