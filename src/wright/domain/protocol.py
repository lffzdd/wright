from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

from .model.llm.tool_lookup import REFERENCE
from .model.mcp import mcp_server_of
from .model.tool import ModelVisibleTool, ToolCall, ToolResult
from .model.tool_names import (
    CALL_TOOL,
    LEGACY_TOOL_NAMES,
    TOOL_SEARCH,
    api_tool_name,
)

# Deferred tools beyond this many are not listed as stubs. Providers cap the
# number of functions per request (OpenAI: 128), and baseline tools need room:
# the stubs never take more than what the baseline tools leave under that cap.
DEFERRED_STUB_LIMIT = 64
MAX_FUNCTIONS_PER_REQUEST = 128
STUB_PARAMETERS: dict = {"type": "object"}
# A stub shows its parameters when they fit in this many characters of JSON, so that a simple
# tool can be called right away. Notes on single parameters are kept up to the second length.
_STUB_PARAMETERS_CHARS = 600
_STUB_NOTE_CHARS = 80
_SCALARS = frozenset({"string", "integer", "number", "boolean", "null"})


def build_tool_results_messages(
    tool_tuple: list[tuple[ToolCall, ToolResult]],
) -> list[dict]:
    """One native result per call, preserving the provider's call ID."""
    return [
        {
            "role": "tool",
            "tool_call_id": call.id,
            "content": json.dumps(result.to_model_dict(), ensure_ascii=False),
        }
        for call, result in tool_tuple
    ]


def call_tool_only(
    tools: Sequence[ModelVisibleTool], limit: int | None = None
) -> frozenset[str]:
    """Deferred tools that get no stub and run only through ``call_tool``.

    Tools marked ``stub_to_model=False`` never get one. Of the rest, built-in
    deferred tools take the stub slots first and MCP tools follow, each group
    in assembly order, so the overflow is the tail of MCP tools.
    """
    seen: dict[str, None] = {}
    unstubbed: set[str] = set()
    baseline: set[str] = set()
    for tool in tools:
        if tool.expose_to_model and tool.defer_to_model:
            seen.setdefault(tool.name)
            if not getattr(tool, "stub_to_model", True):
                unstubbed.add(tool.name)
        elif tool.expose_to_model and tool.name not in (TOOL_SEARCH, CALL_TOOL):
            baseline.add(tool.name)
    if limit is None:
        # tool_search and call_tool always keep their two slots, whether they are in the list yet or not.
        limit = max(0, min(DEFERRED_STUB_LIMIT, MAX_FUNCTIONS_PER_REQUEST - 2 - len(baseline)))
    stubbed = [name for name in seen if name not in unstubbed]
    ordered = [name for name in stubbed if mcp_server_of(name) is None]
    ordered += [name for name in stubbed if mcp_server_of(name) is not None]
    return frozenset({*unstubbed, *ordered[limit:]})


def _stub_description(description: str) -> str:
    line = description.strip().splitlines()[0] if description.strip() else ""
    match = re.match(r"(.+?[.!?\u3002])(\s|$)", line)
    sentence = match.group(1) if match else line
    if len(sentence) > 160:
        sentence = sentence[:157].rstrip() + "..."
    # The system prompt says once where the rest is; repeating it per stub costs tokens.
    return sentence.strip()


def _stub_parameters(parameters: Mapping[str, Any]) -> dict:
    """The parameters in short, or ``STUB_PARAMETERS`` when they are long or a short form would mislead."""
    properties = parameters.get("properties")
    if not isinstance(properties, Mapping) or set(parameters) & {"$ref", "allOf", "anyOf", "oneOf", "not", "if"}:
        return dict(STUB_PARAMETERS)
    for notes in (True, False):
        short = {str(name): _stub_property(value, notes) for name, value in properties.items()}
        if None in short.values():
            break
        schema: dict = {"type": "object", "properties": short}
        if parameters.get("required"):
            schema["required"] = list(parameters["required"])
        if len(json.dumps(schema, ensure_ascii=False)) <= _STUB_PARAMETERS_CHARS:
            return schema
    return dict(STUB_PARAMETERS)


def _stub_property(value: Any, notes: bool) -> dict | None:
    """One flat parameter without its finer rules, which the dispatcher checks; None when it is not flat."""
    if not isinstance(value, Mapping):
        return None
    kind = value.get("type")
    short: dict = {"type": kind}
    if kind == "array":
        items = value.get("items")
        if not isinstance(items, Mapping) or items.get("type") not in _SCALARS:
            return None
        short["items"] = {key: items[key] for key in ("type", "enum") if key in items}
    elif not isinstance(kind, str) or kind not in _SCALARS:
        return None
    if "enum" in value:
        short["enum"] = list(value["enum"])
    note = value.get("description")
    if notes and isinstance(note, str) and len(note) <= _STUB_NOTE_CHARS:
        short["description"] = note
    return short


# ``tool_search`` where the provider loads what it finds. The system prompt lists what there is.
_LOOKUP = {
    "name": TOOL_SEARCH,
    "description": "Load more tools, so that you can call them. The system prompt lists them by group.",
    "parameters": {
        "type": "object",
        "properties": {
            "group": {"type": "string", "description": "Group to look in"},
            "names": {"type": "array", "items": {"type": "string"}, "description": "Tools to load, when you know them from the list"},
            "query": {"type": "string", "description": "What the tool should do, in English"},
        },
    },
    "lookup": True,
}


def encode_tools(
    tools: Sequence[ModelVisibleTool], *, lookup: str = "",
) -> tuple[list[dict], dict[str, str]]:
    """Encode the fixed schema list sent with every request.

    Deferred tools are sent as stubs: their name, one sentence and their
    parameters in short, or an open object schema when those are long. The full schema reaches the model through ``tool_search``
    and is enforced by the dispatcher. Deferred tools past the stub limit are
    left out and run through ``call_tool``. Names get API-safe aliases without
    changing executor/permission names.

    With ``lookup`` the provider loads deferred tools itself once they are found: they are left out,
    or marked as held back for a provider that wants to have them (``REFERENCE``).
    """
    if lookup:
        return _with_lookup(tools, lookup)
    overflow = call_tool_only(tools)
    schemas = []
    names = {}
    for tool in tools:
        if not tool.expose_to_model or tool.name in overflow:
            continue
        name = api_tool_name(tool.name)
        if name in names:
            raise ValueError(f"Duplicate native tool name: {name}")
        names[name] = tool.name
        schema = {**tool.to_dict(), "name": name}
        if tool.defer_to_model:
            schema["description"] = _stub_description(schema["description"])
            schema["parameters"] = _stub_parameters(schema["parameters"] or {"properties": {}})
        elif not schema["parameters"]:
            schema["parameters"] = {"type": "object", "properties": {}}
        # Provider adapters own the Chat/Responses-specific function wrapper.
        schemas.append(schema)
    _add_legacy_names(names)
    return schemas, names


def _with_lookup(tools: Sequence[ModelVisibleTool], lookup: str) -> tuple[list[dict], dict[str, str]]:
    schemas, names = encode_tools([tool for tool in tools if not tool.defer_to_model and tool.name not in (TOOL_SEARCH, CALL_TOOL)])
    if any(tool.name == TOOL_SEARCH for tool in tools):
        schemas.append(_LOOKUP)
        names[TOOL_SEARCH] = TOOL_SEARCH
    for tool in tools:
        if not (tool.expose_to_model and tool.defer_to_model):
            continue
        name = api_tool_name(tool.name)
        if name in names:
            raise ValueError(f"Duplicate native tool name: {name}")
        names[name] = tool.name
        if lookup == REFERENCE:
            schemas.append({
                **tool.to_dict(), "name": name, "parameters": tool.parameters or {"type": "object", "properties": {}},
                "deferred": True,
            })
    return schemas, names


def _add_legacy_names(names: dict[str, str]) -> None:
    # Input-only: resumed histories still contain legacy names the model may
    # repeat. They are never advertised, so they cannot collide in ``tools``.
    exposed = set(names.values())
    for legacy, canonical in LEGACY_TOOL_NAMES.items():
        if canonical in exposed and legacy not in names:
            names[legacy] = canonical
