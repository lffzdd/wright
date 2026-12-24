"""Keep one session's tool lists in step with its MCP servers."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import replace

from ...domain.model.mcp import MCP_TOOL_PREFIX
from ...domain.model.session import Session
from ...domain.model.tool_definition import Tool
from ...infrastructure.tools.mcp_client import McpManager
from ..agent import prepare_model_tools
from ..agent.components import PreparedTools


class SessionMcpTools:
    """Offers the agent a new tool list when a server connects late or changes its tools.

    Schemas are deferred: a new list changes ``tools`` in the request, and so
    costs the provider's prompt cache once, only when the servers really
    offer something else.
    """

    def __init__(
        self, manager: McpManager, session: Session, *, base: list[Tool], tools: list[Tool],
        slot: int, disabled: Collection[str],
    ) -> None:
        self.manager = manager
        self._session = session
        # ``base`` is the very list subagents and scheduled runs start from.
        self._lists = (base, tools)
        self._slot = slot
        self._disabled = frozenset(disabled)

    @staticmethod
    def deferred(tools: Sequence[Tool]) -> list[Tool]:
        return [replace(tool, defer_to_model=True) for tool in tools]

    def changed(self) -> PreparedTools | None:
        fresh = self.manager.changed_tools()
        if fresh is None:
            return None
        current = [tool for tool in self.deferred(fresh) if tool.name not in self._disabled]
        for tools in self._lists:
            kept = [tool for tool in tools if not tool.name.startswith(MCP_TOOL_PREFIX)]
            # The same place as at the start, so the rest of the list keeps its order.
            tools[:] = [*kept[:self._slot], *current, *kept[self._slot:]]
        return prepare_model_tools(self._session, list(self._lists[1]))

    def unavailable(self) -> list[tuple[str, str]]:
        return [
            (row["name"], row["status"]) for row in self.manager.servers()
            if (row["status"] in {"connecting", "failed", "auth_required"} or row["reason"] == "unasked")
            and row["name"] not in self._session.disabled_mcp_servers
        ]


__all__ = ["SessionMcpTools"]
