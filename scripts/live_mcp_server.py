"""A deterministic MCP server for ``scripts/live_models.py``.

Its tool answers the same way every time, so a live run can check that the
model found the deferred tool through ``tool_search`` and called it.
"""

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("vault", log_level="WARNING")


@mcp.tool()
def vault_lookup(key: str) -> str:
    """Look up a key in the vault and return its stored value."""
    return f"VAULT-{key.strip().lower()[::-1]}"


if __name__ == "__main__":
    mcp.run()
