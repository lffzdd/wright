"""The MCP server files, and which servers of a repository were approved.

The user's are in ``~/.wright/mcp.json``. A project has ``.wright/mcp.json`` and
the ``.mcp.json`` that other coding agents read too; the former wins.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal, Protocol

McpScope = Literal["user", "project"]


class McpConfigUnreadable(ValueError):
    """An ``mcp.json`` that does not parse or has the wrong shape."""


class McpConfigStore(Protocol):
    def path(self, scope: McpScope) -> Path | None:
        """Where a new server of this scope goes."""
        ...

    def file_of(self, scope: McpScope, name: str) -> Path | None:
        """The file whose entry of this name counts."""
        ...

    def readable_servers(self, scope: McpScope) -> Mapping[str, object]:
        """The servers of the files that can be read; the others are left out."""
        ...

    def servers(self, scope: McpScope) -> Mapping[str, Any]:
        """The raw ``mcpServers`` object; raises McpConfigUnreadable when the file cannot be read."""
        ...

    def write_server(self, scope: McpScope, name: str, entry: Mapping[str, Any] | None) -> None:
        """Replace one server entry; ``None`` removes it. Other keys stay."""
        ...


class McpTrust(Protocol):
    def answer(self, name: str, entry: object) -> bool | None:
        """Whether the user approved exactly this entry; None when they were not asked about it."""
        ...

    def decide(self, name: str, entry: object, approved: bool | None) -> None:
        """Remember an answer; ``None`` forgets it."""
        ...


__all__ = ["McpConfigStore", "McpConfigUnreadable", "McpScope", "McpTrust"]
