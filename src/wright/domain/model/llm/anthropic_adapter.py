"""Anthropic Messages API wire encoding.  Values are plain dicts, never SDK types.

The request keeps Wright's provider-neutral contract: the tools list is the
session's fixed list, and history is replayed append-only.  An assistant turn
that came from this API is replayed from ``provider_state["anthropic_content"]``
exactly as received, so thinking blocks keep their signatures.

``cache_control`` breakpoints go on the last system block (the tools render
before it, so tools and system are cached together) and after the messages the
request names: its end, and the places before reminders that may be taken out
later.  Earlier breakpoints from previous requests stay readable.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from copy import deepcopy
from typing import Any

from .events import ContentDone
from .model_adapters import _with_tool_images, normalize_tool_schema
from .tool_changes import is_tool_change
from .tool_lookup import found_tools, is_held_back, search_calls
from .tool_text import result_text

CACHE_CONTROL = {"type": "ephemeral"}
# Blocks the API accepts a cache_control marker on.
_CACHEABLE = {"text", "image", "document", "tool_use", "tool_result"}
_DATA_URL = re.compile(r"^data:(?P<media>[^;,]+);base64,(?P<data>.*)$", re.DOTALL)
_MODEL_VERSION = re.compile(r"^claude-(?P<family>[a-z]+)-(?P<major>\d+)(?:-(?P<minor>\d{1,2}))?(?:-|$)")

# The API takes four marks in all; the system prompt or the tools have one.
MAX_MESSAGE_BREAKPOINTS = 3

_STOP_REASONS = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "tool_use": "tool_calls",
    "max_tokens": "length",
    "refusal": "refusal",
    "pause_turn": "incomplete:pause_turn",
}


def supports_adaptive_thinking(model: str) -> bool:
    """Claude 4.6 and later take ``thinking: {"type": "adaptive"}``.

    Older models (Opus/Sonnet 4.5, Haiku 4.5 and earlier) take budget-based
    thinking instead, so Wright sends no thinking setting to them.
    """
    version = _version(model)
    if version is None:
        return False
    family, major, minor = version
    if family in {"fable", "mythos"} or major >= 5:
        return True
    return major == 4 and minor >= 6 and family in {"opus", "sonnet"}


def checks_thinking_binding(model: str) -> bool:
    """Models that check a replayed thinking block's conversation prefix.

    Claude Fable/Mythos 5.1 and later, and Opus/Sonnet/Haiku 5.5 and later.
    Only these get ``thinking.block_binding``.
    """
    version = _version(model)
    if version is None:
        return False
    family, major, minor = version
    floor = (5, 1) if family in {"fable", "mythos"} else (5, 5)
    return (major, minor) >= floor


def takes_tool_changes(model: str) -> bool:
    """Models that let tools join or leave partway: Claude Opus 4.8, and 5 and later."""
    version = _version(model)
    return version is not None and (version[1] >= 5 or version == ("opus", 4, 8))


def takes_lookup(model: str) -> bool:
    """Models that load tools by reference: Claude 4.5 and later."""
    version = _version(model)
    return version is not None and version[1:] >= (4, 5)


def _version(model: str) -> tuple[str, int, int] | None:
    match = _MODEL_VERSION.match(model.strip().lower().rsplit("/", 1)[-1])
    if match is None:
        return None
    return match["family"], int(match["major"]), int(match["minor"] or 0)


def stop_reason_to_finish(stop_reason: str | None) -> str:
    if not stop_reason:
        return "incomplete:missing_stop_reason"
    return _STOP_REASONS.get(stop_reason, f"incomplete:{stop_reason}")


class MessagesAdapter:
    """Encode internal conversation values for the Anthropic Messages API."""

    def __init__(
        self, attachment_data_url: Callable[[str], str],
        artifact_data_url: Callable[[dict], str] | None = None,
    ) -> None:
        self._attachment_data_url = attachment_data_url
        self._artifact_data_url = artifact_data_url

    def encode_tools(self, tools: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        """Tools in the given order; arguments are validated locally, not with ``strict``."""
        encoded = []
        for tool in tools:
            item = normalize_tool_schema(tool)
            held = {"defer_loading": True} if is_held_back(tool) else {}
            encoded.append({
                "name": item["name"], "description": item["description"], "input_schema": item["parameters"], **held,
            })
        return encoded

    def encode_request(
        self,
        messages: Sequence[dict[str, Any]],
        *,
        cache_breakpoints: tuple[int, ...] | None = None,
        tools: list[dict[str, Any]] | None = None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Return ``(system, messages)`` with cache breakpoints placed.

        ``cache_breakpoints`` are counts of leading internal messages to mark;
        ``None`` marks the end.  When
        ``tools`` is given and there is no system prompt, the last tool
        definition carries the first breakpoint instead. Those among them that are held back are
        loaded by naming them in the result of the search that found them.
        """
        system: list[dict[str, Any]] = []
        turns: list[dict[str, Any]] = []
        # For each internal message index: how many wire blocks existed after it.
        ends: list[tuple[int, int]] = []
        # Tool images arrive as request-only user messages; they belong to no index.
        sources = {id(message) for message in messages}
        # A change of the tools goes right before a reply or at the end, after all that the user's turn holds.
        waiting: list[dict[str, Any]] = []
        held = {tool["name"] for tool in tools or () if tool.get("defer_loading")}
        searches = search_calls(messages) if held else frozenset()
        for raw in _with_tool_images(messages, self._artifact_data_url):
            projected = id(raw) not in sources
            role = str(raw.get("role", "user"))
            if role == "system" and not turns:
                text = _text(raw.get("content"))
                if text:
                    system.append({"type": "text", "text": text})
            elif is_tool_change(raw):
                waiting += self._change_blocks(raw)
            elif role == "assistant":
                blocks = self._assistant_blocks(raw)
                if waiting and blocks and turns and turns[-1]["role"] == "user":
                    turns.append({"role": "system", "content": waiting})
                    waiting = []
                _append(turns, "assistant", blocks)
            elif role == "tool":
                _append(turns, "user", [{
                    "type": "tool_result",
                    "tool_use_id": str(raw.get("tool_call_id", "")),
                    "content": (_references(raw, held) if raw.get("tool_call_id") in searches else [])
                    or _text(result_text(raw.get("content"))),
                }])
            else:
                # Later system messages (none today) stay operator text in the user turn.
                _append(turns, "user", self._user_blocks(raw))
            if not projected:
                ends.append((len(turns), len(turns[-1]["content"]) if turns else 0))
        if waiting:
            turns.append({"role": "system", "content": waiting})
        if system:
            system[-1]["cache_control"] = dict(CACHE_CONTROL)
        elif tools:
            # One that is held back takes no mark.
            last = next((tool for tool in reversed(tools) if not tool.get("defer_loading")), None)
            if last is not None:
                last["cache_control"] = dict(CACHE_CONTROL)
        for count in (len(ends),) if cache_breakpoints is None else cache_breakpoints[-MAX_MESSAGE_BREAKPOINTS:]:
            if 0 < count <= len(ends):
                _mark_last_cacheable(turns, *ends[count - 1])
        return system, turns

    def _change_blocks(self, raw: dict[str, Any]) -> list[dict[str, Any]]:
        blocks: list[dict[str, Any]] = [
            {"type": "tool_removal", "tool": {"type": "tool_reference", "name": str(name)}}
            for name in raw.get("tools_removed") or ()
        ]
        blocks += [
            {"type": "tool_addition", "tool": {"type": "tool_definition", "definition": definition}}
            for definition in self.encode_tools(raw.get("tools_added") or ())
        ]
        if text := _text(raw.get("content")):
            blocks.append({"type": "text", "text": text})
        return blocks

    def _assistant_blocks(self, raw: dict[str, Any]) -> list[dict[str, Any]]:
        state = raw.get("provider_state")
        if isinstance(state, dict) and isinstance(state.get("anthropic_content"), list):
            return deepcopy(state["anthropic_content"])
        blocks: list[dict[str, Any]] = []
        text = _text(raw.get("content"))
        if text:
            blocks.append({"type": "text", "text": text})
        for call in raw.get("tool_calls") or []:
            if not isinstance(call, dict) or not isinstance(call.get("function"), dict):
                continue
            try:
                arguments = json.loads(call["function"].get("arguments") or "{}")
            except (TypeError, ValueError):
                arguments = {}
            blocks.append({
                "type": "tool_use",
                "id": str(call.get("id", "")),
                "name": str(call["function"].get("name", "")),
                "input": arguments if isinstance(arguments, dict) else {},
            })
        return blocks

    def _user_blocks(self, raw: dict[str, Any]) -> list[dict[str, Any]]:
        blocks: list[dict[str, Any]] = []
        parts = raw.get("parts")
        if isinstance(parts, list):
            for part in parts:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "text" and part.get("text"):
                    blocks.append({"type": "text", "text": str(part["text"])})
                elif part.get("type") == "image":
                    url = part.get("data_url") or self._attachment_data_url(str(part.get("attachment_id", "")))
                    blocks.append(_image_block(str(url)))
        if not blocks:
            text = _text(raw.get("content"))
            if text:
                blocks.append({"type": "text", "text": text})
        return blocks

    def decode_message(self, message: dict[str, Any]) -> ContentDone:
        """Map one complete Messages response (as a dict) to the neutral terminal event."""
        content: list[str] = []
        reasoning: list[str] = []
        calls: list[dict[str, Any]] = []
        blocks = [block for block in message.get("content") or [] if isinstance(block, dict)]
        for block in blocks:
            kind = block.get("type")
            if kind == "text":
                content.append(str(block.get("text", "")))
            elif kind == "thinking":
                reasoning.append(str(block.get("thinking", "")))
            elif kind == "tool_use":
                calls.append({
                    "id": str(block.get("id", "")),
                    "type": "function",
                    "function": {
                        "name": str(block.get("name", "")),
                        "arguments": json.dumps(block.get("input") or {}, ensure_ascii=False),
                    },
                })
        stop_reason = message.get("stop_reason")
        finish = stop_reason_to_finish(stop_reason)
        state: dict[str, Any] = {
            "anthropic_content": deepcopy(blocks),
            "anthropic_model": str(message.get("model", "")),
            "anthropic_stop_reason": str(stop_reason or ""),
        }
        if isinstance(message.get("stop_details"), dict):
            state["anthropic_stop_details"] = deepcopy(message["stop_details"])
        return ContentDone(
            content="".join(content),
            reasoning="".join(reasoning),
            tool_calls=calls,
            finish_reason=finish,
            provider_state=state,
        )


def has_anthropic_state(message: dict[str, Any]) -> bool:
    state = message.get("provider_state")
    return isinstance(state, dict) and "anthropic_content" in state


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    return json.dumps(value, ensure_ascii=False)


def _references(raw: dict[str, Any], held: set[str]) -> list[dict[str, Any]]:
    """The found tools by name. The API refuses a name it has no definition for."""
    return [{"type": "tool_reference", "tool_name": tool["name"]} for tool in found_tools(raw) if tool["name"] in held]


def _image_block(url: str) -> dict[str, Any]:
    match = _DATA_URL.match(url)
    if match is None:
        return {"type": "image", "source": {"type": "url", "url": url}}
    return {
        "type": "image",
        "source": {"type": "base64", "media_type": match["media"], "data": match["data"]},
    }


def _append(turns: list[dict[str, Any]], role: str, blocks: list[dict[str, Any]]) -> None:
    """Add blocks, merging into the previous turn of the same role.

    Tool results and the tool-image message that follows them become one user
    turn, which is also what the API would do with consecutive user turns.
    """
    if not blocks:
        return
    if turns and turns[-1]["role"] == role:
        turns[-1]["content"].extend(blocks)
    else:
        turns.append({"role": role, "content": blocks})


def _mark_last_cacheable(turns: list[dict[str, Any]], turn_count: int, block_count: int) -> None:
    """Mark the last cacheable block at or before the given position."""
    for turn_index in range(turn_count - 1, -1, -1):
        blocks = turns[turn_index]["content"]
        start = block_count if turn_index == turn_count - 1 else len(blocks)
        for block in reversed(blocks[:start]):
            if block.get("type") in _CACHEABLE:
                block["cache_control"] = dict(CACHE_CONTROL)
                return


__all__ = [
    "CACHE_CONTROL",
    "MessagesAdapter",
    "checks_thinking_binding",
    "has_anthropic_state",
    "stop_reason_to_finish",
    "supports_adaptive_thinking",
    "takes_lookup",
    "takes_tool_changes",
]
