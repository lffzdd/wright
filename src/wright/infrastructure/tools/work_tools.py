"""The tools through which an agent proposes a change to its own instructions, or a new preset. Only the user can do either."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ...domain.model.tool import ToolAccess, ToolResult
from ...domain.model.tool_definition import Tool
from ...domain.model.tool_names import SUGGEST_INSTRUCTIONS, SUGGEST_PRESET

_MAX_CHARS = 1_000
_MAX_WISH_CHARS = 2_000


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



def _suggest_preset(arguments: dict[str, Any], runtime: Any) -> ToolResult:
    return ToolResult.success({
        "wish": str(arguments.get("wish") or "").strip(),
        "note": "The user sees this with a button. It opens the page where a preset is put together from what it is to do, for them "
                "to look at and create. Nothing exists and no page is open yet, so do not say that it is created, ready or open. "
                "Say in one sentence that they can go on with the button, then stop.",
    })


# Seldom needed, so it is only named until it is.
suggest_preset_tool = Tool(
    name=SUGGEST_PRESET,
    description=(
        "Begin a new preset for the user: an agent of their own with a name, instructions and abilities, which they can use again "
        "and which can start at set times. Call it when they ask for a preset or an agent of their own. "
        "Writing a file does not make one."
    ),
    parameters={
        "type": "object",
        "properties": {
            "wish": {
                "type": "string", "maxLength": _MAX_WISH_CHARS,
                "description": "What it is to do, with everything the user said about it in this conversation, the times too, in "
                               "their language. Leave out if they did not say: never fill in an earlier one from memory",
            },
        },
        "additionalProperties": False,
    },
    call=_suggest_preset,
    defer_to_model=True,
    access_descriptor=lambda arguments: ToolAccess.internal_read(reason="show a new preset to begin"),
)


__all__ = ["suggest_instructions_tool", "suggest_preset_tool"]
