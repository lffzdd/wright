"""The tool through which an agent proposes a change to its own instructions. Only the user can make the change."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ...domain.model.tool import ToolAccess, ToolResult
from ...domain.model.tool_definition import Tool
from ...domain.model.tool_names import SUGGEST_INSTRUCTIONS

_MAX_CHARS = 1_000


def _only_the_change(instructions: str, old: str, new: str) -> tuple[str, str]:
    """Without the lines both have. Copied along, a later change to one of them would stand in the way of this one."""
    before, after = old.split("\n"), new.split("\n")
    while len(before) > 1 and len(after) > 1 and before[0] == after[0]:
        before, after = before[1:], after[1:]
    while len(before) > 1 and len(after) > 1 and before[-1] == after[-1]:
        before, after = before[:-1], after[:-1]
    short = "\n".join(before)
    return (short, "\n".join(after)) if instructions.count(short) == 1 else (old, new)


def suggest_instructions_tool(current: Callable[[], tuple[str, str]]) -> Tool:
    """``current`` gives the id of the work the conversation runs as, and its instructions."""

    def call(arguments: dict[str, Any], runtime: Any) -> ToolResult:
        work_id, instructions = current()
        old, new = (str(arguments.get(key) or "").strip() for key in ("old", "new"))
        if old == new:
            return ToolResult.fail("Nothing would change. Give the new text, or the old text to take out.")
        if old and instructions.count(old) != 1:
            return ToolResult.fail(
                "old has to be in your instructions exactly once. Copy it from between <work> and </work>, or leave it out to add a line."
            )
        old, new = _only_the_change(instructions, old, new)
        return ToolResult.success({
            "work": work_id, "old": old, "new": new,
            "note": "The user sees this with a button and decides. Nothing has changed yet, so do not say it is saved. "
                    "Follow their wish in this conversation anyway.",
        })

    return Tool(
        name=SUGGEST_INSTRUCTIONS,
        description=(
            "Propose a change to your own instructions (<work>), with which every later conversation with you begins. "
            "Call it when the user says how you are to do your work from now on (\"always\", \"next time too\"), also against "
            "what an instruction says. Not for this once only."
        ),
        parameters={
            "type": "object",
            "properties": {
                "old": {"type": "string", "description": "Only the line it replaces, copied exactly. Leave out to add a line"},
                "new": {
                    "type": "string", "maxLength": _MAX_CHARS,
                    "description": "One short rule, worded like your other instructions. Empty to take old out",
                },
            },
            "required": ["new"],
            "additionalProperties": False,
        },
        call=call,
        access_descriptor=lambda arguments: ToolAccess.internal_read(reason="show a change to the instructions"),
    )


__all__ = ["suggest_instructions_tool"]
