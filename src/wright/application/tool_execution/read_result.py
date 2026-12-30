"""Reading an earlier result of this conversation that is no longer sent with it.

A file can be read again, but a command may answer differently by now, take minutes
or change something. The records keep every result as the model got it, so that one
is given back; nothing is stored a second time. The model is offered this only
while there is something to read (``PromptManager.visible_schema_tools``).
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from ...domain.model.llm.tool_text import result_text
from ...domain.model.recorded_call import call_line
from ...domain.model.tool import ArtifactRef, ToolAccess, ToolResult
from ...domain.model.tool_definition import Tool
from ...domain.model.tool_names import READ_RESULT
from ...domain.model.tool_runtime import ToolRuntime
from ...utils.token_counter import BYTES_PER_TOKEN, IMAGE_TOKENS, tool_image_references

_MOST_BYTES = 30_000


def read_result(id: str, offset: int = 0, runtime: ToolRuntime | None = None) -> ToolResult:
    recorded = runtime.capabilities.recorded_result if runtime is not None and runtime.capabilities is not None else None
    if recorded is None:
        raise RuntimeError("reading an earlier result requires the conversation")
    message = recorded(id.strip())
    if message is None:
        return ToolResult.fail(f"This conversation has no tool result {id!r}")
    text = str(result_text(message["content"]))
    # As when it was first sent, only pictures of the call itself. They are sent with the call they name: now this one.
    pictures = [
        replace(ArtifactRef(**reference), call_id=runtime.tool_call_id)
        for reference in tool_image_references(message) if reference.get("call_id") == message.get("tool_call_id")
    ]
    # The parts go through the text and then the pictures, each picture counting as one character.
    size = len(text) + len(pictures)
    offset = max(0, offset)
    if offset >= size > 0:
        return ToolResult.fail(f"The result has only {size} characters")
    tokens = runtime.last_request.result_tokens if runtime.last_request is not None else None
    # In bytes, as tokens are estimated: a Chinese character takes three.
    room = _MOST_BYTES if tokens is None else min(_MOST_BYTES, tokens * 3)
    part = text[offset:offset + room].encode("utf-8", "replace")[:room].decode("utf-8", "ignore")
    end = offset + len(part)
    shown: list[ArtifactRef] = []
    if end >= len(text):
        fitting = (room - len(part.encode("utf-8", "replace"))) // (IMAGE_TOKENS * BYTES_PER_TOKEN)
        first = end - len(text)
        shown = pictures[first:first + (fitting if part else max(1, fitting))]
        end += len(shown)
    return ToolResult.success({
        **_answered(message, runtime),
        "content": part,
        **({"next_offset": end, "characters": size} if end < size else {}),
    }, artifacts=tuple(shown))


def _answered(message: dict[str, Any], runtime: ToolRuntime) -> dict[str, str]:
    """What the result was of. The model picks an id from a list, and sees here when it took the wrong one."""
    recorded = runtime.capabilities.recorded_call if runtime.capabilities is not None else None
    call = recorded(str(message.get("tool_call_id") or "")) if recorded is not None else None
    if not call:
        return {}
    name, about = call_line(call)
    return {"result_of": f"{name}: {about}"}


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
