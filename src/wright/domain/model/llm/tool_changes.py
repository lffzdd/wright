"""Tools that join or leave a conversation partway, in the request that carries them.

A request keeps the tool list and the system prompt its conversation began with. What came later is
in a message at the place where it began to hold: ``{"role": "system", "content": what to know,
"tools_added": [schema, ...], "tools_removed": [name, ...]}``. Providers with a form of their own for
this get it from their adapter. For all others ``with_tools_upfront`` puts everything at the start.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

_GPT = re.compile(r"^gpt-(?P<major>\d+)(?:\.(?P<minor>\d+))?(?:-|$)")
_REFUSAL = re.compile(r"additional_tools|tool_addition|tool_removal|tool_definition|inline-tools|role.{0,12}system", re.IGNORECASE)


def is_tool_change(message: Mapping[str, Any]) -> bool:
    return "tools_added" in message or "tools_removed" in message


def tools_after(tools: Sequence[dict[str, Any]], changes: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """The tools by name once these changes hold too."""
    held = {str(tool.get("name") or ""): tool for tool in tools}
    for change in changes:
        for name in change.get("tools_removed") or ():
            held.pop(str(name), None)
        held.update({str(tool.get("name") or ""): tool for tool in change.get("tools_added") or ()})
    return held


def with_tools_upfront(
    messages: Sequence[dict[str, Any]], tools: Sequence[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The same request for a provider that takes tools only at the start."""
    changes = [message for message in messages if is_tool_change(message)]
    if not changes:
        return list(messages), list(tools)
    rest = [message for message in messages if not is_tool_change(message)]
    notes = "\n\n".join(text for change in changes if (text := str(change.get("content") or "")))
    if notes:
        if rest and rest[0].get("role") == "system":
            text = f"{rest[0].get('content') or ''}\n\n{notes}"
            parts = {"parts": [{"type": "text", "text": text}]} if "parts" in rest[0] else {}
            rest[0] = {**rest[0], "content": text, **parts}
        else:
            rest.insert(0, {"role": "system", "content": notes})
    return rest, list(tools_after(tools, changes).values())


def gpt_takes_changes(model: str) -> bool:
    """OpenAI documents loading tools later for GPT-5.4 and up."""
    match = _GPT.match(model.strip().lower().rsplit("/", 1)[-1])
    return match is not None and (int(match["major"]), int(match["minor"] or 0)) >= (5, 4)


def refuses_changes(error: Exception) -> bool:
    """Whether a provider turned a request down because of the message that changes the tools."""
    return getattr(error, "status_code", 0) in {400, 422} and _REFUSAL.search(str(error)) is not None


__all__ = [
    "gpt_takes_changes", "is_tool_change", "refuses_changes", "tools_after", "with_tools_upfront",
]
