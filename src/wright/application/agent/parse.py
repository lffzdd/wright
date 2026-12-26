"""Turn parsing. Wire-message assembly stays in the LLM adapter."""

from __future__ import annotations

import json
from collections.abc import Collection
from dataclasses import dataclass, field, replace
from typing import Literal

from ...domain.model.llm.events import ContentDone
from ...domain.model.llm.wire import assistant_message
from ...domain.model.mcp import MCP_TOOL_PREFIX
from ...domain.model.tool import ToolCall


class TurnAbort(Exception):
    """An incomplete or invalid provider response cannot be executed."""


@dataclass
class ParsedTurn:
    kind: Literal["final", "tool_calls"]
    parsed: dict
    assistant_message: dict
    final_answer: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)


def reply_was_cut(finish_reason: str | None) -> bool:
    """The reply stopped without the provider ending it, so the connection broke."""
    reason = finish_reason or ""
    return reason == "incomplete" or reason.startswith("incomplete:missing_")


class EmptyReply(TurnAbort):
    """The model ended its turn without a word or a call."""


def parse_turn(response: ContentDone, *, silence_ends: bool = False) -> ParsedTurn:
    """``silence_ends``: an empty reply is the end of the work, not a reply that got lost."""
    # "function_call" is the legacy name some compatible servers still send.
    if response.finish_reason not in {None, "stop", "tool_calls", "function_call"}:
        raise TurnAbort(f"Response did not complete: {response.finish_reason}")

    message = assistant_message(response)
    calls: list[ToolCall] = []
    ids: set[str] = set()
    for item in response.tool_calls:
        if not isinstance(item, dict) or item.get("type") != "function":
            raise TurnAbort("Expected a native function tool call")
        call_id = item.get("id")
        function = item.get("function")
        if not isinstance(call_id, str) or not call_id or call_id in ids:
            raise TurnAbort("Tool call IDs must be non-empty and unique")
        if (
            not isinstance(function, dict)
            or not isinstance(function.get("name"), str)
            or not function["name"]
        ):
            raise TurnAbort(f"Missing function name for {call_id}")
        raw_arguments = function.get("arguments")
        if raw_arguments is None or (isinstance(raw_arguments, str) and not raw_arguments.strip()):
            # Several OpenAI-compatible servers send "" for a call without
            # parameters. That is an empty object, not malformed JSON.
            raw_arguments = "{}"
        if isinstance(raw_arguments, dict):
            raw_arguments = json.dumps(raw_arguments)
        try:
            arguments = json.loads(raw_arguments)
        except (KeyError, TypeError, json.JSONDecodeError) as exc:
            raise TurnAbort(
                f"Invalid JSON arguments for {function['name']}: {exc}"
            ) from exc
        if not isinstance(arguments, dict):
            raise TurnAbort(f"Arguments for {function['name']} must be an object")
        ids.add(call_id)
        calls.append(ToolCall(function["name"], arguments, call_id))

    parsed = {
        "content": response.content,
        "reasoning": response.reasoning,
        "reasoning_ms": response.reasoning_ms,
        "request_id": response.request_id,
        "tool_calls": [
            {"id": call.id, "name": call.name, "arguments": call.arguments}
            for call in calls
        ],
        "final_answer": None if calls else response.content,
        "finish_reason": response.finish_reason,
    }
    if calls:
        return ParsedTurn("tool_calls", parsed, message, tool_calls=calls)
    if response.finish_reason in {"tool_calls", "function_call"}:
        raise TurnAbort("Response contains neither tool calls nor a final answer")
    if not response.content.strip() and not silence_ends:
        raise EmptyReply("Response contains neither tool calls nor a final answer")
    return ParsedTurn("final", parsed, message, final_answer=response.content)


def _wrapped(function: dict, names: Collection[str]) -> list[tuple[str, str]]:
    """The calls, as name and arguments, that a model put inside this one; empty when it is an ordinary call."""
    try:
        arguments = json.loads(function["arguments"])
    except (KeyError, TypeError, ValueError):
        return []
    if not isinstance(arguments, dict) or set(arguments) != {"tool_uses"} or not isinstance(arguments["tool_uses"], list):
        return []
    if str(function.get("name")).startswith(MCP_TOOL_PREFIX):
        return []  # Wright does not know what its arguments mean
    inner = []
    for use in arguments["tool_uses"]:
        if not isinstance(use, dict) or not isinstance(use.get("parameters"), dict):
            return []
        name = str(use.get("recipient_name") or "").removeprefix("functions.")
        if name not in names:
            return []
        inner.append((name, json.dumps(use["parameters"], ensure_ascii=False)))
    return inner


def unwrap_calls(response: ContentDone, names: Collection[str]) -> ContentDone:
    """Make a call that holds several calls into those calls, wherever the reply is kept or sent again.

    OpenAI models know a tool that runs others at the same time and sometimes write its
    arguments, ``{"tool_uses": [...]}``, under the name of a tool they do have. ``names`` are
    the tools of this request; a call that holds anything else is left for validation to refuse.
    """
    split: dict[str, list[tuple[str, str, str]]] = {}
    calls: list[dict] = []
    for item in response.tool_calls:
        function = item.get("function") if isinstance(item, dict) else None
        inner = _wrapped(function, names) if isinstance(function, dict) and item.get("id") else []
        if not inner:
            calls.append(item)
            continue
        first = item["id"]
        split[first] = [
            (first if number == 1 else f"{first}_{number}", name, arguments)
            for number, (name, arguments) in enumerate(inner, 1)
        ]
        calls += [
            {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}
            for call_id, name, arguments in split[first]
        ]
    if not split:
        return response
    state = {
        key: [part for item in value for part in _split_item(item, split)] if isinstance(value, list) else value
        for key, value in response.provider_state.items()
    }
    return replace(response, tool_calls=calls, provider_state=state)


def _split_item(item: object, split: dict[str, list[tuple[str, str, str]]]) -> list:
    """One item of a provider's own reply; ``call_id`` names the call in Responses, ``id`` in Messages."""
    if not isinstance(item, dict) or "name" not in item:
        return [item]
    if item.get("call_id") in split:
        rest = {key: value for key, value in item.items() if key != "id"}  # an item id is used once
        return [
            {**(item if number == 0 else rest), "call_id": call_id, "name": name, "arguments": arguments}
            for number, (call_id, name, arguments) in enumerate(split[item["call_id"]])
        ]
    if item.get("id") in split:
        return [
            {**item, "id": call_id, "name": name, "input": json.loads(arguments)}
            for call_id, name, arguments in split[item["id"]]
        ]
    return [item]


def rename_call(turn: ParsedTurn, call: ToolCall, name: str, wire_name: str) -> None:
    """Make a reply say that it called another tool, wherever it is kept or sent again.

    Left as it was, the model would see its slip succeed and repeat it.
    """
    call.name = name
    for recorded in turn.parsed["tool_calls"]:
        if recorded["id"] == call.id:
            recorded["name"] = name
    kept = []
    for item in turn.assistant_message.get("tool_calls") or ():
        if item.get("id") == call.id:
            item = {**item, "function": {**item["function"], "name": wire_name}}
            if "name" in item:
                item["name"] = wire_name
        kept.append(item)
    turn.assistant_message["tool_calls"] = kept
    # Some providers get their own items back instead: ``call_id`` in Responses, ``id`` in Messages.
    state = turn.assistant_message.get("provider_state")
    if isinstance(state, dict):
        turn.assistant_message["provider_state"] = {
            key: [
                {**item, "name": wire_name}
                if isinstance(item, dict) and "name" in item and call.id in (item.get("call_id"), item.get("id")) else item
                for item in value
            ] if isinstance(value, list) else value
            for key, value in state.items()
        }


__all__ = ["EmptyReply", "ParsedTurn", "TurnAbort", "parse_turn", "rename_call", "reply_was_cut", "unwrap_calls"]
