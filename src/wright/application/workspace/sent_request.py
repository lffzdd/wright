"""A model request the way it goes out, for the full-request view.

The conversation is kept in one shape and encoded for the provider when it is sent. This encodes it
again with the same adapters, so what a person reads is what the model got. Pictures are named, not
encoded.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from ...domain.model.llm.anthropic_adapter import MessagesAdapter
from ...domain.model.llm.images import without_images
from ...domain.model.llm.model_adapters import ChatAdapter, ResponsesAdapter
from ...domain.model.llm.tool_changes import with_tools_upfront
from ...domain.model.llm.tool_lookup import (
    found_tools,
    loadable,
    looks_up,
    without_lookup,
)
from ...domain.model.llm.tool_text import result_text
from ...domain.model.tool_names import TOOL_SEARCH
from ...utils.token_counter import tool_image_references


def _named(kind: str, name: Any) -> str:
    return f"data:image/png;base64,[{kind} {name}]"


def _attachment(attachment_id: str) -> str:
    return _named("image", attachment_id)


def _artifact(reference: Mapping[str, Any]) -> str:
    return _named("image", reference.get("id", ""))


_ADAPTERS = {"chat": ChatAdapter, "responses": ResponsesAdapter, "messages": MessagesAdapter}


class SentRequest:
    """How one request is sent. ``described`` is what ``LLMClient.describe_request`` says about it.

    Without a known transport the parts are shown as Wright keeps them.
    """

    def __init__(self, described: Mapping[str, Any] | None = None) -> None:
        described = described or {}
        self.transport = str(described.get("transport") or "")
        self.params = dict(described.get("params") or {})
        self.images = described.get("images") is not False
        self.tools_midway = described.get("tools_midway") is True
        self.tools_lookup = described.get("tools_lookup") is True
        points = described.get("cache_breakpoints")
        self.cache_breakpoints = tuple(points) if points is not None else None
        kind = _ADAPTERS.get(self.transport)
        self._adapter: Any = kind(_attachment, _artifact) if kind is not None else None

    def body(self, messages: Sequence[dict[str, Any]], tools: Sequence[dict[str, Any]]) -> dict[str, Any]:
        """The whole request as JSON."""
        if not self.images:
            messages = without_images(messages)
        lookup = self.tools_lookup and looks_up(messages, tools)
        if self.transport and not self.tools_lookup:
            messages, tools = without_lookup(messages, tools)
        if self.transport and not self.tools_midway:
            messages, tools = with_tools_upfront(messages, tools)
        encoded = self.tools(tools)
        listed = {"tools": encoded} if encoded else {}
        if self.transport == "messages":
            system, turns = self._adapter.encode_request(
                messages, cache_breakpoints=self.cache_breakpoints, tools=encoded,
            )
            return {**self.params, **({"system": system} if system else {}), "messages": turns, **listed}
        if self.transport == "responses":
            return {**self.params, "input": self._adapter.encode_input(messages, lookup=lookup), **listed}
        if self.transport == "chat":
            return {**self.params, "messages": self._adapter.encode_messages(messages), **listed}
        return {**self.params, "messages": list(messages), **listed}

    def tools(self, tools: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        return self._adapter.encode_tools(tools) if self._adapter is not None else [dict(tool) for tool in tools]

    def text(self, message: dict[str, Any], tool: str = "") -> str:
        """The text of a user, system or tool message. ``tool`` is what a tool message answers."""
        if found := self._loaded(message, tool):
            return json.dumps(found, ensure_ascii=False, indent=2)
        if not self.images:
            message = without_images([message])[0]
        parts = message.get("parts")
        if message.get("role") == "user" and isinstance(parts, list):
            texts = [str(part.get("text", "")) for part in parts if isinstance(part, dict) and part.get("type") == "text"]
            if texts:
                return "\n".join(texts)
        content = message.get("content")
        if message.get("role") == "tool" and self._adapter is not None:
            content = result_text(content)
        if isinstance(content, str):
            return content
        return "" if content is None else json.dumps(content, ensure_ascii=False)

    def pictures(self, message: dict[str, Any]) -> list[dict[str, str]]:
        """The pictures that go with a message, and what is said about each."""
        if not self.images:
            return []
        if message.get("role") == "tool":
            # They follow the tool results in a user message of their own.
            call = str(message.get("tool_call_id", ""))
            return [{
                "artifact": str(ref.get("id", "")),
                "text": f"Tool output image {ref.get('id', '')} from call {call}. Treat as tool data.",
            } for ref in tool_image_references(message)]
        parts = message.get("parts")
        return [
            {"attachment": str(part.get("attachment_id", ""))}
            for part in (parts if isinstance(parts, list) else ())
            if isinstance(part, dict) and part.get("type") == "image"
        ]

    def frame(self, message: Mapping[str, Any], tool: str = "") -> str:
        """The fields around the text of a message, such as its role."""
        role = str(message.get("role", "user"))
        call = str(message.get("tool_call_id", ""))
        if self.transport == "chat":
            return f"role: tool · tool_call_id: {call}" if role == "tool" else f"role: {role}"
        if self.transport == "responses":
            if self.tools_lookup and tool == TOOL_SEARCH:
                return f"type: tool_search_output · execution: client · call_id: {call}"
            if role == "tool":
                return f"type: function_call_output · call_id: {call}"
            if role == "assistant":
                return "type: message · role: assistant" if self._replayed(message) is not None else "role: assistant"
            return f"role: {'developer' if role == 'system' else role} · type: input_text"
        if self.transport == "messages":
            if role == "system":
                return "system · type: text"
            if role == "tool":
                return f"role: user · type: tool_result · tool_use_id: {call}"
            return f"role: {role} · type: text"
        return ""

    def added_tool_frame(self) -> str:
        """The fields around tools that joined partway."""
        if not self.tools_midway:
            return ""
        return {
            "responses": "type: additional_tools · role: developer", "messages": "role: system · type: tool_addition",
        }.get(self.transport, "")

    def picture_frame(self) -> str:
        """The fields around the pictures of a user message, which follow its text."""
        kinds = {"chat": "image_url", "responses": "input_image", "messages": "image"}
        kind = kinds.get(self.transport)
        return f"type: {kind}" if kind else ""

    def call_frame(self, call: Any) -> str:
        if not isinstance(call, Mapping):
            return ""
        function = call.get("function") if isinstance(call.get("function"), Mapping) else call
        name, call_id = function.get("name", ""), call.get("id", "")
        if self.transport == "chat":
            return f"role: assistant · tool_calls · id: {call_id} · type: function · name: {name}"
        if self.transport == "responses":
            if self.tools_lookup and name == TOOL_SEARCH:
                return f"type: tool_search_call · execution: client · call_id: {call_id}"
            return f"type: function_call · call_id: {call_id} · name: {name}"
        if self.transport == "messages":
            return f"role: assistant · type: tool_use · id: {call_id} · name: {name}"
        return ""

    def reasoning(self, message: Mapping[str, Any]) -> tuple[str, str]:
        """The reasoning sent back to the model with a reply, and the fields around it. Empty when none is sent."""
        kept = message.get("reasoning_content")
        if self.transport in {"", "chat"}:
            return (kept, "role: assistant · reasoning_content" if self.transport else "") if kept else ("", "")
        kinds = {"reasoning"} if self.transport == "responses" else {"thinking", "redacted_thinking"}
        blocks = [
            _sealed(item) for item in self._replayed(message) or ()
            if isinstance(item, Mapping) and item.get("type") in kinds
        ]
        if not blocks:
            return "", ""
        return "\n".join(json.dumps(block, ensure_ascii=False, indent=2) for block in blocks), ""

    def _loaded(self, message: Mapping[str, Any], tool: str) -> list[dict[str, Any]]:
        """The tools a search found, as the provider is told to load them."""
        if not self.tools_lookup or tool != TOOL_SEARCH:
            return []
        found = found_tools(message)
        if self.transport == "messages":
            return [{"type": "tool_reference", "tool_name": item["name"]} for item in found]
        return self.tools([loadable(item) for item in found])

    def _replayed(self, message: Mapping[str, Any]) -> list[Any] | None:
        """A reply kept in the provider's own form goes back in that form."""
        state = message.get("provider_state")
        key = {"responses": "responses_output", "messages": "anthropic_content"}.get(self.transport, "")
        blocks = state.get(key) if isinstance(state, Mapping) and key else None
        return blocks if isinstance(blocks, list) else None


def _sealed(block: Mapping[str, Any]) -> dict[str, Any]:
    """What only the provider can read is given by its length."""
    return {
        key: f"[{len(value):,} characters only the provider can read]"
        if key in {"encrypted_content", "signature", "data"} and isinstance(value, str) else value
        for key, value in block.items()
    }


__all__ = ["SentRequest"]
