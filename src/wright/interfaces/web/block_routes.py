"""HTTP adapter for the blocks an agent is put together from: in the settings, and in one session."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ...application.composition.blocks import BlockSettings
from ...domain.model.settings import SettingsError
from .errors import error_detail


class BlocksRequest(BaseModel):
    scope: Literal["user", "project"] = "user"
    # Block ids in the order of the board, or the name of a preset. null goes back to what applies otherwise.
    blocks: list[str] | None = Field(default=None, max_length=100)


class SavedBlocksRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    # null forgets the set.
    blocks: list[str] | None = Field(default=None, max_length=100)


class ToolSwitchRequest(BaseModel):
    names: list[str] = Field(min_length=1, max_length=200)
    on: bool


def add_block_routes(router: APIRouter, settings: str, auth: Any, root_dependency: Any) -> None:
    base = f"{settings}/blocks"

    def run(root: Path | None, action: Callable[[BlockSettings], dict[str, Any]]) -> dict[str, Any]:
        try:
            return action(BlockSettings(root))
        except SettingsError as exc:
            raise HTTPException(status_code=400, detail=error_detail(exc)) from exc

    @router.get(base)
    def read_blocks(_: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        return run(root, BlockSettings.describe)

    @router.put(base)
    def choose_blocks(body: BlocksRequest, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        return run(root, lambda blocks: blocks.choose(body.scope, body.blocks))

    @router.put(f"{base}/saved")
    def save_blocks(body: SavedBlocksRequest, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        return run(root, lambda blocks: blocks.save_set(body.name, body.blocks))

    @router.put(f"{settings}/tools")
    def switch_tools(body: ToolSwitchRequest, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        return run(root, lambda blocks: blocks.switch_tools(body.names, body.on))

    @router.get(f"{settings}/tools/{{name}}")
    def read_tool(name: str, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        return run(root, lambda blocks: blocks.tool(name))


__all__ = ["add_block_routes"]
