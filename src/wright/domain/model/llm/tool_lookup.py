"""Rarely used tools that a request only names, and loads once the model asks for one.

The model finds them with ``tool_search``, which Wright runs. Its result is an ordinary one in the
conversation; the adapters give it to the provider as loaded tools, in the provider's own form:
a ``tool_search_output`` for OpenAI, ``tool_reference`` blocks for Claude. A schema marked
``lookup`` is ``tool_search`` in such a request. One marked ``deferred`` goes to Claude's API,
which shows it to the model only after a reference to it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from ..tool_names import TOOL_SEARCH, api_tool_name
from .tool_changes import gpt_takes_changes

# How a provider takes found tools: whole in the answer to the search, or by name.
CLIENT = "client"
REFERENCE = "reference"

_REFUSAL = re.compile(r"tool_search|defer_loading|tool_reference|input\[\d+\]\.tools", re.IGNORECASE)
# OpenAI takes none of these at the top of a tool's parameters.
_NOT_AT_THE_TOP = frozenset({"allOf", "anyOf", "oneOf", "enum", "not"})


def is_held_back(tool: Mapping[str, Any]) -> bool:
    """The provider gets this one, the model does not see it yet."""
    return bool(tool.get("deferred"))


def looks_up(messages: Iterable[Mapping[str, Any]], tools: Iterable[Mapping[str, Any]]) -> bool:
    """Whether tools are loaded in the provider's own form in this request."""
    return any(tool.get("lookup") for tool in tools) or any(
        tool.get("lookup") for message in messages for tool in message.get("tools_added") or ()
    )


def gpt_takes_lookup(model: str) -> bool:
    return gpt_takes_changes(model)


def refuses_lookup(error: Exception) -> bool:
    return getattr(error, "status_code", 0) in {400, 422} and _REFUSAL.search(str(error)) is not None


def search_calls(messages: Iterable[Mapping[str, Any]]) -> frozenset[str]:
    """The ids of the calls that looked for tools."""
    return frozenset(
        str(call.get("id", "")) for message in messages for call in message.get("tool_calls") or ()
        if isinstance(call, Mapping) and isinstance(call.get("function"), Mapping)
        and call["function"].get("name") == TOOL_SEARCH
    )


def found_tools(message: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The schemas in the result of a search, under the names a provider knows them by."""
    try:
        data = json.loads(message.get("content") or "")["data"]
        return [
            {
                "name": api_tool_name(str(tool["name"])), "description": str(tool.get("description") or ""),
                "parameters": tool.get("parameters") or {"type": "object", "properties": {}},
            }
            for tool in data["tools"]
        ]
    except (ValueError, TypeError, KeyError):
        # Failed, or folded away.
        return []


def loadable(tool: Mapping[str, Any]) -> dict[str, Any]:
    """The schema with parameters OpenAI takes; what it would refuse is said in words."""
    parameters = tool["parameters"]
    if parameters.get("type") == "object" and not _NOT_AT_THE_TOP & set(parameters):
        return dict(tool)
    kept = {key: value for key, value in parameters.items() if key not in _NOT_AT_THE_TOP}
    said = f"{tool['description']}\nThe arguments must match: {json.dumps(parameters, ensure_ascii=False)}"
    return {**tool, "description": said, "parameters": {**kept, "type": "object"}}


def without_lookup(
    messages: Sequence[dict[str, Any]], tools: Sequence[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The same request for a provider without a form for it: what was found is listed like any other tool."""
    calls = search_calls(messages)
    listed = [_unmarked(tool) for tool in tools if not is_held_back(tool)]
    names = {tool.get("name") for tool in listed}
    for message in messages:
        if message.get("role") == "tool" and message.get("tool_call_id") in calls:
            for tool in found_tools(message):
                if tool["name"] not in names:
                    names.add(tool["name"])
                    # Its parameters are in the result of the search.
                    listed.append({**tool, "parameters": {"type": "object"}})
    kept = [
        {**message, "tools_added": [_unmarked(tool) for tool in message["tools_added"]]}
        if message.get("tools_added") else message for message in messages
    ]
    return kept, listed


def _unmarked(tool: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in tool.items() if key != "lookup"}


__all__ = [
    "CLIENT", "REFERENCE", "found_tools", "gpt_takes_lookup", "is_held_back", "loadable", "looks_up",
    "refuses_lookup", "search_calls", "without_lookup",
]
