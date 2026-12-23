"""What an MCP server offers besides tools: resources to read and prompts to start from.

Resources become two tools per server, ``list_resources`` and ``read_resource``,
so turning a server off, permission rules and large results work as for its own
tools. Prompts are commands for the person, never for the model.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from ...core.lazy_import import lazy_module
from ...domain.model.mcp import redact
from .mcp_connection import McpServerError

mcp_types = lazy_module("mcp.types")

LIST_RESOURCES = "list_resources"
READ_RESOURCE = "read_resource"
MOST_RESOURCES = 1_000


def resource_tools(taken: Sequence[str]) -> list[Any]:
    """The two tools, unless the server has tools of these names itself."""
    tools = [
        mcp_types.Tool(
            name=LIST_RESOURCES,
            description="List the resources (documents, records, files) this server offers, and the URI templates for more.",
            inputSchema={"type": "object", "properties": {}, "additionalProperties": False},
        ),
        mcp_types.Tool(
            name=READ_RESOURCE,
            description=f"Read one resource of this server by its URI, as {LIST_RESOURCES} gives it or filled in from a template.",
            inputSchema={
                "type": "object", "properties": {"uri": {"type": "string", "minLength": 1}},
                "required": ["uri"], "additionalProperties": False,
            },
        ),
    ]
    return [] if {tool.name for tool in tools} & set(taken) else tools


def listing_result(resources: list[Any], templates: list[Any], *, cut: bool) -> Any:
    """What ``list_resources`` answers, as a tool result of the protocol."""
    def row(item: Any, address: str) -> dict[str, Any] | None:
        if not isinstance(item, dict) or not isinstance(item.get(address), str):
            return None
        return {key: item[key] for key in (address, "name", "title", "description", "mimeType", "size") if item.get(key)}

    answer: dict[str, Any] = {"resources": [found for item in resources if (found := row(item, "uri"))]}
    if shown := [found for item in templates if (found := row(item, "uriTemplate"))]:
        answer["templates"] = shown
    if cut:
        answer["note"] = f"only the first {MOST_RESOURCES} are listed"
    return _text_result(json.dumps(answer, ensure_ascii=False, indent=1))


def reading_result(raw: Any) -> Any:
    """What ``resources/read`` answered, as a tool result: images are shown and other files saved."""
    contents = raw.get("contents") if isinstance(raw, dict) else None
    if not isinstance(contents, list):
        raise McpServerError("protocol", "resources/read did not return contents")
    blocks = []
    for item in contents:
        kind = str(item.get("mimeType") or "") if isinstance(item, dict) else ""
        if kind.startswith("image/") and isinstance(item.get("blob"), str):
            blocks.append({"type": "image", "data": item["blob"], "mimeType": kind})
        else:
            blocks.append({"type": "resource", "resource": item})
    return mcp_types.CallToolResult.model_validate({"content": blocks or [{"type": "text", "text": "The resource is empty."}]})


def _text_result(text: str) -> Any:
    return mcp_types.CallToolResult(content=[mcp_types.TextContent(type="text", text=text)])


def prompt_text(raw: Any, secrets: Sequence[str]) -> str:
    """The messages of ``prompts/get`` as one message of the person."""
    messages = mcp_types.GetPromptResult.model_validate(raw).messages
    parts = []
    # A prompt may show the model an example of its own answer.
    labelled = any(message.role != "user" for message in messages)
    for message in messages:
        block = message.content
        text = getattr(block, "text", None) or getattr(getattr(block, "resource", None), "text", None)
        if text is None:
            uri = getattr(block, "uri", None) or getattr(getattr(block, "resource", None), "uri", None)
            text = f"[{block.type} {uri or 'content'} left out: only text can be part of a prompt]"
        parts.append(f"{message.role.capitalize()}: {text}" if labelled else text)
    cleaned = "\n\n".join(parts).encode("utf-8", "replace").decode("utf-8")
    return redact(cleaned, secrets).strip()


__all__ = [
    "LIST_RESOURCES", "MOST_RESOURCES", "READ_RESOURCE", "listing_result", "prompt_text", "reading_result",
    "resource_tools",
]
