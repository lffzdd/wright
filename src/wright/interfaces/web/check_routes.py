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
    begun_with,
    made_of,
)
from ...application.workspace.journal import ChangeJournalError, SessionChangeJournal
from ...core.logger import get_logger
from ...core.paths import project_id as project_id_of
from ...domain.model.work import WorkError
from ...domain.model.workspace.copy import short_changes
from .check_runs import CheckRuns
from .errors import error_detail
from .runtime_manager import RuntimeManager, RuntimeManagerError
from .work_routes import WorkRequest, drafted

logger = get_logger(__name__)


class KeepRequest(BaseModel):
    prompt: str = Field(max_length=MAX_CHECK_CHARS)
    # The conversation on the workbench it comes from, with the answer given there.
    session_id: str = Field(default="", max_length=200)
    answer: str = Field(default="", max_length=200_000)
    tokens: int | None = Field(default=None, ge=0)
    # Any call of the turn that gave the answer: that turn may have changed files.
    call_id: str = Field(default="", max_length=200)


class RunRequest(BaseModel):
    project_id: str = Field(default="", max_length=200)
    # None of them is all.
    ids: list[str] = Field(default=[], max_length=100)
    # What is changed on the workbench and not saved.
    draft: WorkRequest | None = None


def _done_in(state: Any, call_id: str) -> tuple[list[dict[str, Any]], dict[str, bytes | None]]:
    """What the turn with this call changed, and the same files as they were before it."""
    if (named := state.tool_executions.get(call_id)) is None:
        return [], {}
    # What a subagent changes is recorded under the call that started it.
    calls = {call_id for call_id, record in state.tool_executions.items() if record.run_id == named.run_id}
    journal = SessionChangeJournal(state)
    try:
        changes, before = journal.turn_changes(calls), journal.before(calls)
    except (ChangeJournalError, OSError):
        logger.info("the files of a kept answer are not known", exc_info=True)
        return [], {}
    return short_changes(changes), before


def add_check_routes(router: APIRouter, auth: Any, manager: RuntimeManager) -> None:
    runs = CheckRuns()

    def view(work_id: str, project_id: str) -> dict[str, Any]:
        states = runs.states(work_id)
        checks = WorkChecks().list(work_id)
        root = manager.sessions_of(project_id).project_root if checks else None
        return {
            "made": made_of(work_id, root) if checks else None, "project": root.name if root else "",
            "checks": [
                {**{key: value for key, value in item.items() if key != "start"}, "state": states.get(item["id"], "")}
                for item in checks
            ],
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
            given = start = None
            if body.answer and body.session_id:
                state = manager.get(body.session_id).runtime.session_state
                directory = manager.sessions_of(project_id)
                changes, before = _done_in(state, body.call_id)
                start = begun_with(project_id_of(directory.project_root), before)
                given = answer_of(
                    body.answer, made_of(work_id, directory.project_root, state.work or {"blocks": state.blocks}), tokens=body.tokens, seconds=None,
                    model=state.model_name, refused=[], project=directory.project_root.name,
                    changes=changes, read_only="",
                )
            WorkChecks().keep(work_id, body.prompt, given, start)

        return answer(work_id, project_id, add)

    @router.post("/works/{work_id}/checks/run")
    def run(work_id: str, body: RunRequest, _: None = auth) -> dict[str, Any]:
        return answer(
            work_id, body.project_id, lambda: runs.start(
                work_id, body.ids, manager.sessions_of(body.project_id),
                drafted(work_id, body.draft) if body.draft else None,
            ),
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
