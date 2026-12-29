"""The tool through which an agent says which block it lacks, so that the user can put it on with one click."""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

from ...domain.model.tool import ToolAccess, ToolResult
from ...domain.model.tool_definition import Tool
from ...domain.model.tool_names import SUGGEST_BLOCKS
from ...domain.model.tool_runtime import ToolRuntime

# What a task can fail for. Blocks that only make work easier, such as the plan, are never suggested.
WORTH_SUGGESTING = {
    "read": "open files", "edit": "change files", "shell": "run commands, Git", "background": "keep servers running",
    "web": "web pages and search", "browser": "use a website", "git": "push, pull requests",
    "schedule": "do it later or regularly", "memory": "remember for other conversations",
    "knowledge": "search the user's documents", "images": "make pictures", "mcp": "the user's connected services",
}


def suggest_blocks(blocks: list[str], runtime: ToolRuntime) -> ToolResult:
    return ToolResult.success({
        "suggested": list(dict.fromkeys(blocks)),
        "note": "The user sees this with a button to add it, and you go on once they have. Say in one sentence what is missing, then stop.",
    })


def suggest_blocks_tool(missing: Collection[str]) -> Tool | None:
    """For an agent without these blocks; nothing when none of them is worth a suggestion."""
    named = [name for name in WORTH_SUGGESTING if name in missing]
    if not named:
        return None

    def call(arguments: dict[str, Any], runtime: ToolRuntime) -> ToolResult:
        return suggest_blocks(arguments["blocks"], runtime)

    return Tool(
        name=SUGGEST_BLOCKS,
        description=(
            "The user built you without some abilities. When a request cannot be done without one, offer to add it. "
            "Do first what you can do. Never offer one for what your tools or a plain answer can do, or just because it might help. "
            "Missing: " + "; ".join(f"{name} ({WORTH_SUGGESTING[name]})" for name in named) + "."
        ),
        parameters={
            "type": "object",
            "properties": {
                "blocks": {
                    "type": "array", "minItems": 1, "maxItems": 3, "items": {"type": "string", "enum": named},
                    "description": "Only those the request needs",
                },
            },
            "required": ["blocks"],
            "additionalProperties": False,
        },
        call=call,
        access_descriptor=lambda arguments: ToolAccess.internal_read(reason="show which ability is missing"),
    )


__all__ = ["WORTH_SUGGESTING", "suggest_blocks_tool"]
