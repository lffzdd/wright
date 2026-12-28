"""HTTP adapter for the public registry of MCP servers. The query is all that leaves this computer."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from ...application.composition.mcp_registry import (
    McpRegistryError,
    search_mcp_registry,
)
from .errors import error_detail


def add_mcp_registry_routes(router: APIRouter, auth: Any) -> None:
    @router.get("/settings/mcp-registry")
    def search(search: str = Query(min_length=1, max_length=100), _: None = auth) -> dict[str, Any]:
        try:
            return {"servers": search_mcp_registry(search)}
        except McpRegistryError as exc:
            raise HTTPException(status_code=502, detail=error_detail(exc)) from exc


__all__ = ["add_mcp_registry_routes"]
