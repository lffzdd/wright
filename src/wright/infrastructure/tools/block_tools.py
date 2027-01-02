"""The tool through which an agent says which block it lacks, so that the user can put it on with one click."""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import dataclass
from typing import Any

from ...domain.model.tool import ToolAccess, ToolResult
from ...domain.model.tool_definition import Tool
from ...domain.model.tool_names import SUGGEST_BLOCKS
from ...domain.model.tool_runtime import ToolRuntime

# What a task can fail for. Blocks that only make work easier, such as the plan, are never suggested.
WORTH_SUGGESTING = {
    "read": "open files", "edit": "change files", "shell": "run commands, Git",
    "web": "web pages and search", "browser": "use a website", "git": "push, pull requests, notebooks",
    "schedule": "do it later or regularly", "memory": "remember for other conversations",
    "knowledge": "search the user's documents", "images": "make pictures", "mcp": "the user's connected services",
}


@dataclass(frozen=True)
class Decision:
    """What the user said to an offered block. Neither when they wrote a message instead."""

    added: bool = False
    words: str = ""
    message: bool = False


# Waits for the user. None when nobody is there to decide now.
Decide = Callable[[list[str], ToolRuntime], "Decision | None"]


def suggest_blocks(blocks: list[str], runtime: ToolRuntime, decide: Decide | None = None) -> ToolResult:
    suggested = list(dict.fromkeys(blocks))
    decision = decide(suggested, runtime) if decide is not None else None
    runtime.raise_if_cancelled()
    if decision is None:
        return ToolResult.success({
            "suggested": suggested,
            "note": "The user sees this with a button to add it, and you go on once they have. Say in one sentence what is missing, then stop.",
        })
    if decision.added:
        return ToolResult.success({
            "suggested": suggested, "added": suggested,
            "note": "The user added it. You have its tools from now on: go on with the request.",
        })
    if decision.message:
        note = "Not added. The user wrote something else instead, which follows."
    elif decision.words:
        note = "Not added. The user answered this instead: follow it."
    else:
        note = (
            "The user does not want it added. Do what they asked another way if your tools allow it, "
            "else say in one sentence what you cannot do. Do not offer it again for this request."
        )
    return ToolResult.success({
        "suggested": suggested, "added": [], **({"answer": decision.words} if decision.words else {}), "note": note,
    })


def suggest_blocks_tool(missing: Collection[str], decide: Decide | None = None) -> Tool | None:
    """For an agent without these blocks; nothing when none of them is worth a suggestion."""
    named = [name for name in WORTH_SUGGESTING if name in missing]
    if not named:
        return None

    def call(arguments: dict[str, Any], runtime: ToolRuntime) -> ToolResult:
        return suggest_blocks(arguments["blocks"], runtime, decide)

    return Tool(
        name=SUGGEST_BLOCKS,
        description=(
            "The user built you without some abilities. When a request cannot be done without one, offer to add it and wait for the answer. "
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
        # It waits for a person.
        timeout_owner="tool",
    )


__all__ = ["WORTH_SUGGESTING", "Decide", "Decision", "suggest_blocks_tool"]
