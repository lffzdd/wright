"""HTTP adapter for taking over from other coding agents: look first, then take what the person ticked."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ...application.composition.migration import migration
from ...application.migration.service import MigrationError
from .errors import error_detail


class ImportRequest(BaseModel):
    items: list[str] = Field(max_length=2_000)


def add_import_routes(router: APIRouter, base: str, auth: Any, root_dependency: Any) -> None:
    def answer(work: Callable[[], Any]) -> Any:
        try:
            return work()
        except (MigrationError, OSError, ValueError) as exc:
            raise HTTPException(status_code=409, detail=error_detail(exc)) from exc

    @router.get(f"{base}/import")
    def import_tools(_: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        return {"tools": migration(root).tools()}

    @router.get(f"{base}/import/{{tool}}")
    def preview_import(tool: Literal["claude", "codex"], _: None = auth, root: Path | None = root_dependency) -> Any:
        return answer(lambda: migration(root).preview(tool))

    @router.post(f"{base}/import/{{tool}}")
    def take_import(
        tool: Literal["claude", "codex"], body: ImportRequest, _: None = auth, root: Path | None = root_dependency,
    ) -> Any:
        return answer(lambda: migration(root).take(tool, set(body.items)))


__all__ = ["add_import_routes"]
