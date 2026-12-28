"""HTTP adapter for the knowledge base: one project's documents, and those of all projects."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from ...application.composition.knowledge import KnowledgeLibrary
from ...application.composition.settings import knowledge_library
from ...domain.model.knowledge import KnowledgeError
from ...domain.model.settings import SettingsError
from .errors import error_detail

Where = Literal["project", "everywhere"]


class KnowledgeSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2_000)
    top_k: int = Field(default=5, ge=1, le=10)


class KnowledgeAddRequest(BaseModel):
    where: Where
    # A file or folder on this computer, or the address of a page.
    path: str = Field(default="", max_length=4_000)
    url: str = Field(default="", max_length=4_000)


class KnowledgeRemoveRequest(BaseModel):
    where: Where
    id: str = Field(min_length=1, max_length=4_200)


class KnowledgeIndexRequest(BaseModel):
    rebuild: bool = False


def add_knowledge_routes(router: APIRouter, settings: str, auth: Any, root_dependency: Any) -> None:
    base = f"{settings}/knowledge"

    def run(root: Path | None, action: Callable[[KnowledgeLibrary], Any]) -> Any:
        try:
            return action(knowledge_library(root))
        except (KnowledgeError, SettingsError) as exc:
            status = 400 if isinstance(exc, KnowledgeError) else 409
            raise HTTPException(status_code=status, detail=error_detail(exc)) from exc

    def changed(root: Path | None, action: Callable[[KnowledgeLibrary], None]) -> dict[str, Any]:
        """Change the sources, start indexing them, and return what the page shows."""
        def apply(library: KnowledgeLibrary) -> dict[str, Any]:
            action(library)
            library.start()
            return library.status()

        return run(root, apply)

    @router.get(f"{base}/status")
    def read_status(_: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        return run(root, lambda library: library.status())

    @router.post(f"{base}/index")
    def index(body: KnowledgeIndexRequest, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        def start(library: KnowledgeLibrary) -> dict[str, Any]:
            library.start(rebuild=body.rebuild)
            return library.status()

        return run(root, start)

    @router.post(f"{base}/sources")
    def add_source(body: KnowledgeAddRequest, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        everywhere = body.where == "everywhere"
        if body.url:
            return changed(root, lambda library: library.add_page(body.url, everywhere))
        return changed(root, lambda library: library.add_path(body.path, everywhere))

    @router.get(f"{base}/sources/files")
    def source_files(
        where: Where, id: Annotated[str, Query(min_length=1, max_length=4_200)],
        _: None = auth, root: Path | None = root_dependency,
    ) -> dict[str, Any]:
        return run(root, lambda library: library.files(id, where == "everywhere"))

    @router.post(f"{base}/sources/remove")
    def remove_source(body: KnowledgeRemoveRequest, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        return changed(root, lambda library: library.remove(body.id, body.where == "everywhere"))

    # One file per request; the page asks for indexing after the last one.
    @router.post(f"{base}/files")
    async def add_file(
        where: Annotated[Where, Form()], name: Annotated[str, Form(min_length=1, max_length=1_000)],
        file: Annotated[UploadFile, File()], _: None = auth, root: Path | None = root_dependency,
    ) -> dict[str, Any]:
        try:
            content = await file.read()
        finally:
            await file.close()
        await asyncio.to_thread(run, root, lambda library: library.add_file(name, content, where == "everywhere"))
        return {}

    @router.post(f"{base}/search")
    def search(body: KnowledgeSearchRequest, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        return run(root, lambda library: library.search(body.query, body.top_k))


__all__ = ["add_knowledge_routes"]
