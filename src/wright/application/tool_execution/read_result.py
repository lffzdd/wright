"""Reading an earlier result of this conversation that is no longer sent with it.

A file can be read again, but a command may answer differently by now, take minutes
or change something. The records keep every result as the model got it, so that one
is given back; nothing is stored a second time. The model is offered this only
while there is something to read (``PromptManager.visible_schema_tools``).
"""

from __future__ import annotations

from dataclasses import replace

from ...domain.model.llm.tool_text import result_text
from ...domain.model.tool import ArtifactRef, ToolAccess, ToolResult
from ...domain.model.tool_definition import Tool
from ...domain.model.tool_names import READ_RESULT
from ...domain.model.tool_runtime import ToolRuntime
from ...utils.token_counter import tool_image_references

_MOST_BYTES = 30_000


def read_result(id: str, offset: int = 0, runtime: ToolRuntime | None = None) -> ToolResult:
    recorded = runtime.capabilities.recorded_result if runtime is not None and runtime.capabilities is not None else None
    if recorded is None:
        raise RuntimeError("reading an earlier result requires the conversation")
    content = recorded(id.strip())
    if content is None:
        return ToolResult.fail(f"This conversation has no tool result {id!r}")
    text = str(result_text(content))
    offset = max(0, offset)
    if offset >= len(text) > 0:
        return ToolResult.fail(f"The result has only {len(text)} characters")
    tokens = runtime.last_request.result_tokens if runtime.last_request is not None else None
    # In bytes, as tokens are estimated: a Chinese character takes three.
    room = _MOST_BYTES if tokens is None else min(_MOST_BYTES, tokens * 3)
    part = text[offset:offset + room].encode("utf-8", "replace")[:room].decode("utf-8", "ignore")
    end = offset + len(part)
    # A picture is sent only with the call it belongs to, which is this one now.
    pictures = tuple(
        replace(ArtifactRef(**reference), call_id=runtime.tool_call_id)
        for reference in tool_image_references({"role": "tool", "content": content})
    ) if offset == 0 else ()
    return ToolResult.success({
        "content": part,
        **({"next_offset": end, "characters": len(text)} if end < len(text) else {}),
    }, artifacts=pictures)


read_result_tool = Tool(
    name=READ_RESULT,
    description="Read an earlier tool result that was left out of the conversation, as it was then. Nothing runs again.",
    parameters={
        "type": "object",
        "properties": {
            "id": {"type": "string", "description": "As given where the result was, such as msg_42"},
            "offset": {"type": "integer", "minimum": 0, "description": "Where to go on: next_offset of the part before"},
        },
        "required": ["id"],
    },
    call=lambda args, runtime: read_result(**args, runtime=runtime),
    # Only there after a long pause, so the frozen list of tools does not name it.
    list_in_system_prompt=False,
    required_capabilities=frozenset({"recorded_result"}),
    access_descriptor=lambda _: ToolAccess.internal_read(),
    is_concurrency_safe=lambda _: True,
)

__all__ = ["read_result", "read_result_tool"]
