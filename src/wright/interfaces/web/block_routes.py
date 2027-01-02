"""HTTP adapter for the blocks an agent is put together from: in the settings, and in one session."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ...application.composition.blocks import BlockSettings
from ...domain.model.blocks import LAYOUT_COLUMNS, MAX_GROUP_NAME_CHARS, BlockPlace
from ...domain.model.settings import SettingsError
from .errors import error_detail


class BlocksRequest(BaseModel):
    scope: Literal["user", "project"] = "user"
    # Block ids in the order of the board, or the name of a preset. null goes back to what applies otherwise.
    blocks: list[str] | None = Field(default=None, max_length=100)


class PlaceBody(BaseModel):
    name: str = Field(default="", max_length=MAX_GROUP_NAME_CHARS)
    blocks: list[str] = Field(max_length=100)


class LayoutRequest(BaseModel):
    # Column by column, from top to bottom. null goes back to how they come.
    columns: list[Annotated[list[PlaceBody], Field(max_length=100)]] | None = Field(default=None, max_length=LAYOUT_COLUMNS)


class ToolSwitchRequest(BaseModel):
    names: list[str] = Field(min_length=1, max_length=200)
    on: bool


LayoutColumns = Annotated[list[Annotated[list[PlaceBody], Field(max_length=100)]], Field(max_length=LAYOUT_COLUMNS)]


def places(columns: list[list[PlaceBody]]) -> list[list[BlockPlace]]:
    return [[BlockPlace(place.name, tuple(place.blocks)) for place in column] for column in columns]


def add_block_routes(router: APIRouter, settings: str, auth: Any, root_dependency: Any) -> None:
    base = f"{settings}/blocks"

    def board(root: Path | None = root_dependency, model: Annotated[str, Query(max_length=200)] = "") -> BlockSettings:
        """The blocks with the costs of a model, by default that of the settings."""
        return BlockSettings(root, model)

    board_dependency = Depends(board)

    def run(blocks: BlockSettings, action: Callable[[BlockSettings], dict[str, Any]]) -> dict[str, Any]:
        try:
            return action(blocks)
        except SettingsError as exc:
            raise HTTPException(status_code=400, detail=error_detail(exc)) from exc

    @router.get(base)
    def read_blocks(_: None = auth, board: BlockSettings = board_dependency) -> dict[str, Any]:
        return run(board, BlockSettings.describe)

    @router.put(base)
    def choose_blocks(body: BlocksRequest, _: None = auth, board: BlockSettings = board_dependency) -> dict[str, Any]:
        return run(board, lambda blocks: blocks.choose(body.scope, body.blocks))

    @router.put(f"{base}/layout")
    def arrange_blocks(body: LayoutRequest, _: None = auth, board: BlockSettings = board_dependency) -> dict[str, Any]:
        columns = None if body.columns is None else places(body.columns)
        return run(board, lambda blocks: blocks.arrange(columns))

    @router.get(f"{base}/{{block_id}}/prompt")
    def read_prompt(block_id: str, _: None = auth, board: BlockSettings = board_dependency) -> dict[str, Any]:
        return run(board, lambda blocks: blocks.prompt(block_id))

    @router.put(f"{settings}/tools")
    def switch_tools(body: ToolSwitchRequest, _: None = auth, board: BlockSettings = board_dependency) -> dict[str, Any]:
        return run(board, lambda blocks: blocks.switch_tools(body.names, body.on))

    @router.get(f"{settings}/tools/{{name}}")
    def read_tool(name: str, _: None = auth, board: BlockSettings = board_dependency) -> dict[str, Any]:
        return run(board, lambda blocks: blocks.tool(name))


__all__ = ["LayoutColumns", "add_block_routes", "places"]
