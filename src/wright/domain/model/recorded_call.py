"""What a recorded tool call was about, in one line that may be shown and sent again."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from ..policy.memory.secrets import bounded_masked_text
from .mcp import is_secret_name
from .tool_names import called_tool, canonical_tool_name

_CHARS = 200


def call_line(function: Mapping[str, Any]) -> tuple[str, str]:
    """The tool of a recorded call by its current name, and its command or first text argument.

    It outlives the call in a conversation, so credentials are left out.
    """
    arguments = function.get("arguments")
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            arguments = {}
    name, arguments = called_tool(str(function.get("name") or ""), arguments if isinstance(arguments, Mapping) else {})
    said = arguments.get("command") or next(
        (value for key, value in arguments.items() if isinstance(value, str) and not is_secret_name(str(key))), "")
    return canonical_tool_name(name), bounded_masked_text(said, _CHARS)


__all__ = ["call_line"]
