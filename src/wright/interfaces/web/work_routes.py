"""HTTP adapter for the works: agents put together from blocks, to start conversations with."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ...application.composition.work_draft import MAX_WISH_CHARS, draft_work
from ...application.composition.works import WorkSettings
from ...domain.model.work import Work, WorkError
from ..i18n import get_locale
from .block_routes import LayoutColumns, places
from .errors import error_detail

logger = logging.getLogger(__name__)


class StarterBody(BaseModel):
    title: str = Field(max_length=80)
    prompt: str = Field(max_length=4_000)


class WorkRequest(BaseModel):
    """The fields to change; those left out stay as they are."""

    name: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=300)
    icon: str | None = Field(default=None, max_length=40)
    color: str | None = Field(default=None, max_length=20)
    instructions: str | None = Field(default=None, max_length=20_000)
    model: str | None = Field(default=None, max_length=200)
    effort: str | None = Field(default=None, max_length=20)
    # null follows the settings.
    blocks: list[str] | None = Field(default=None, max_length=100)
    works: list[str] | None = Field(default=None, max_length=12)
    knowledge: list[str] | None = Field(default=None, max_length=200)
    servers: list[str] | None = Field(default=None, max_length=200)
    skills: list[str] | None = Field(default=None, max_length=200)
    starters: list[StarterBody] | None = Field(default=None, max_length=6)
    # Where the workbench shows its blocks. null is as in the default.
    layout: LayoutColumns | None = None

    def given(self) -> dict[str, Any]:
        values = self.model_dump(exclude_unset=True)
        if self.layout is not None:
            values["layout"] = places(self.layout)
        return values


class WorkPreview(BaseModel):
    work: str = Field(max_length=64)
    values: WorkRequest


def drafted(work_id: str, values: WorkRequest) -> Work:
    return WorkSettings(get_locale()).drafted(work_id, values.given())


class WorkFile(BaseModel):
    text: str = Field(max_length=1_000_000)


class WorkWish(BaseModel):
    text: str = Field(max_length=MAX_WISH_CHARS)
    project_id: str = Field(default="", max_length=200)
    # What new conversations answer with; empty for the one in the settings.
    model: str = Field(default="", max_length=200)
    # What is on the workbench, where the text says what to change about it.
    work: WorkRequest | None = None


def add_work_routes(router: APIRouter, auth: Any, resolve_root: Callable[[str], Path]) -> None:
    def save(work_id: str | None, body: WorkRequest) -> dict[str, Any]:
        try:
            return WorkSettings(get_locale()).save(work_id, body.given())
        except (WorkError, OSError) as exc:
            raise HTTPException(status_code=400, detail=error_detail(exc)) from exc

    def answer(call: Callable[..., dict[str, Any]], value: str) -> dict[str, Any]:
        try:
            return call(value)
        except (WorkError, OSError) as exc:
            raise HTTPException(status_code=400, detail=error_detail(exc)) from exc

    @router.post("/works/draft")
    def draft(body: WorkWish, _: None = auth) -> dict[str, Any]:
        """What a model would put together for this wish. Nothing is saved."""
        root = resolve_root(body.project_id) if body.project_id else None
        work = body.work.model_dump(exclude_unset=True) if body.work else None
        return answer(lambda wish: draft_work(wish, root, work=work, model=body.model), body.text)

    @router.post("/works/preview")
    def preview(body: WorkPreview, _: None = auth) -> dict[str, Any]:
        """What these changes come to, such as the tokens of its instructions. Nothing is saved."""
        return answer(lambda work: WorkSettings(get_locale()).preview(work, body.values.given()), body.work)

    @router.get("/works/{work_id}/file")
    def share_work(work_id: str, _: None = auth) -> dict[str, Any]:
        return answer(WorkSettings(get_locale()).share, work_id)

    @router.post("/works/read")
    def read_shared_work(body: WorkFile, _: None = auth) -> dict[str, Any]:
        """What the file would bring. Nothing is saved."""
        return answer(WorkSettings(get_locale()).read_shared, body.text)

    @router.post("/works/import")
    def take_shared_work(body: WorkFile, _: None = auth) -> dict[str, Any]:
        return answer(WorkSettings(get_locale()).take_shared, body.text)

    @router.get("/works")
    def works(_: None = auth) -> dict[str, Any]:
        works = WorkSettings(get_locale())
        try:
            works.adopt_block_sets()
        except (ValueError, OSError):
            logger.warning("the named sets of blocks could not become works", exc_info=True)
        return works.describe()

    @router.post("/works")
    def new_work(body: WorkRequest, _: None = auth) -> dict[str, Any]:
        return save(None, body)

    @router.put("/works/{work_id}")
    def change_work(work_id: str, body: WorkRequest, _: None = auth) -> dict[str, Any]:
        return save(work_id, body)

    @router.delete("/works/{work_id}")
    def delete_work(work_id: str, _: None = auth) -> dict[str, Any]:
        """Remove it; one that comes with Wright is as it came again."""
        try:
            return WorkSettings(get_locale()).delete(work_id)
        except (WorkError, OSError) as exc:
            raise HTTPException(status_code=400, detail=error_detail(exc)) from exc


__all__ = ["WorkRequest", "add_work_routes", "drafted"]
