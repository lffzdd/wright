"""The tool through which a script run hands in its result as data."""

from __future__ import annotations

from typing import Any

from ...domain.model.tool import ToolAccess, ToolResult
from ...domain.model.tool_definition import Tool
from ...domain.model.tool_names import SUBMIT_RESULT


def result_tool(schema: dict[str, Any]) -> Tool:
    """``schema`` becomes the arguments, so each call is checked against it like any other.

    The session records the call, and that record is the result; nothing is kept here.
    """
    return Tool(
        name=SUBMIT_RESULT,
        description=(
            "Hand in the result of this task as plain values. Whoever asked reads these fields, not your closing text, so the "
            "task is finished only after a call that fits the schema. Call it once, when the work is done and you know every "
            "value; do not make up values you could not find out. After it, end with one short sentence. "
            "A later call replaces the earlier result."
        ),
        parameters=schema,
        call=lambda _arguments, _runtime: ToolResult.success({"note": "The result was received."}),
        access_descriptor=lambda _arguments: ToolAccess(frozenset({"internal_read"}), subject="result"),
        # A resumed session keeps the system prompt it was started with.
        list_in_system_prompt=False,
    )


__all__ = ["result_tool"]
