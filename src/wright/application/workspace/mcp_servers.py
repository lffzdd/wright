"""The conversation's view of its MCP servers: state, tools, and context cost."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from ...domain.model.llm.tool_lookup import is_held_back
from ...domain.model.mcp import mcp_server_of
from ...utils.token_counter import estimate_tools_tokens


def _schema_name(schema: Mapping[str, Any]) -> str:
    function = schema.get("function")
    if isinstance(function, Mapping):
        return str(function.get("name") or "")
    return str(schema.get("name") or "")


def project_mcp_servers(
    servers: Iterable[Mapping[str, Any]],
    disabled: Sequence[str],
    tool_schemas: Sequence[Mapping[str, Any]] = (),
    tool_names: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """One row per configured server.

    ``tokens`` counts the server's tools in the schema list the next request
    sends, nothing where the provider loads them once they are found. MCP tools are deferred, so that is their stubs (name and one
    sentence); full schemas reach the model through tool_search results, and
    tools past the stub limit are not listed at all. Turning a server off
    does not remove its stubs, so its row still counts them.
    """
    # Schemas carry API-safe aliases; ``tool_names`` maps them back.
    aliases = tool_names or {}
    servers = list(servers)
    known = [str(server.get("name") or "") for server in servers]
    by_server: dict[str, list[Mapping[str, Any]]] = {}
    for schema in tool_schemas:
        alias = _schema_name(schema)
        server = mcp_server_of(aliases.get(alias, alias), known)
        if server is not None:
            by_server.setdefault(server, []).append(schema)
    rows = []
    for server in servers:
        name = str(server.get("name") or "")
        # A server that dropped out keeps its tools: the next call connects again.
        connected = server.get("status") in {"connected", "disconnected"}
        status = "disabled" if connected and name in disabled else str(server.get("status") or "failed")
        # A turned-off server keeps its stubs in the list (the prompt cache
        # survives the toggle), so they still count.
        loaded = by_server.get(name, []) if connected else []
        rows.append({
            "name": name,
            "status": status,
            "tool_count": len(server.get("tools") or ()),
            "tokens": estimate_tools_tokens(list(loaded)) if any(not is_held_back(tool) for tool in loaded) else 0,
            "error": server.get("error"),
            # Why, as a short code interfaces have advice for, and tools that were left out.
            "reason": str(server.get("reason") or ""),
            "notes": list(server.get("notes") or ()),
            # Commands a person can type; none while the server is off.
            "prompts": [] if status == "disabled" else list(server.get("prompts") or ()),
            # A server that never connected has nothing to switch on.
            "toggleable": connected,
            # What an untrusted server would run or contact.
            "summary": str(server.get("summary") or ""),
        })
    return rows


__all__ = ["project_mcp_servers"]
