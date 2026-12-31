"""Rarely used tools are only named, and loaded in the provider's own form once they are found."""

import json
from dataclasses import replace

import httpx
import pytest
from openai import OpenAI

from wright.application.agent.context import ContextBuilder, ContextCompactor
from wright.application.agent.tool_changes import follow_tools
from wright.application.tool_execution.tool_search import make_tool_search_tool
from wright.application.workspace.context_usage import classify_context
from wright.application.workspace.sent_request import SentRequest
from wright.domain.model.llm import ModelRequest
from wright.domain.model.llm.anthropic_adapter import MessagesAdapter
from wright.domain.model.llm.lookup_support import tool_lookup_way
from wright.domain.model.llm.model_adapters import ResponsesAdapter
from wright.domain.model.llm.tool_lookup import (
    CLIENT,
    REFERENCE,
    loadable,
    without_lookup,
)
from wright.domain.model.session import MessageRecord
from wright.domain.model.tool import ToolResult
from wright.domain.model.tool_definition import Tool
from wright.domain.model.tool_runtime import ToolRuntime
from wright.domain.prompt import build_system_prompt
from wright.domain.protocol import encode_tools
from wright.infrastructure.llm.llm import LLMClient
from wright.utils.token_counter import estimate_tools_tokens


def _tool(name, about, defer=True):
    return Tool(name=name, description=about, parameters={"type": "object", "properties": {"text": {"type": "string"}}},
                call=lambda arguments, runtime: ToolResult.success("done"), defer_to_model=defer)


TOOLS = [
    _tool("read", "Read a file.", defer=False),
    _tool("mcp__chat__post_message", "Send a message to a channel."),
    _tool("mcp__chat__set_status", "Set the status text."),
    _tool("mcp__pay__refund", "Give a payment back."),
    _tool("create_schedule", "Run something later."),
]
SEARCH = make_tool_search_tool(TOOLS)
ALL = [*TOOLS, SEARCH]


def _search(**arguments):
    result = SEARCH.call(arguments, ToolRuntime(None))
    return result, [tool["name"] for tool in (result.data or {}).get("tools", [])]


def _talk(**arguments):
    result, _ = _search(**arguments)
    return [
        {"role": "system", "content": "You are helpful."},
        {"role": "user", "content": "refund it"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "tool_search", "arguments": json.dumps(arguments)}}]},
        {"role": "tool", "tool_call_id": "c1", "content": json.dumps(result.to_model_dict())},
    ]


def test_the_request_only_names_them():
    schemas, names = encode_tools(ALL, lookup=CLIENT)
    assert [schema["name"] for schema in schemas] == ["read", "tool_search"]
    assert names["mcp__pay__refund"] == "mcp__pay__refund"  # called directly once it is loaded
    prompt = build_system_prompt(TOOLS, lookup=True)
    assert "# More tools" in prompt and "- chat: post_message, set_status\n- pay: refund\n- schedule (reminders; work at a later time, again and again, or whenever a file or a web page changes): create_schedule" in prompt
    assert "listed with one sentence" not in prompt
    assert "# More tools" not in build_system_prompt(TOOLS[:1], lookup=True) + build_system_prompt(TOOLS)


def test_the_image_tool_is_named_once_it_has_a_model():
    picture = _tool("generate_image", "Draw a picture.")
    assert "generate_image" in build_system_prompt([*TOOLS, picture], lookup=True)
    assert "generate_image" not in build_system_prompt([*TOOLS, replace(picture, stub_to_model=False)], lookup=True)


def test_a_group_narrows_the_search():
    assert _search(names=["refund"])[1] == ["mcp__pay__refund"]
    assert _search(group="chat", query="let people see that I am away, status")[1][0] == "mcp__chat__set_status"
    assert set(_search(group="chat")[1]) == {"mcp__chat__post_message", "mcp__chat__set_status"}
    # The wrong group does not hide what is elsewhere.
    assert _search(group="chat", query="refund")[1] == ["mcp__pay__refund"]
    assert _search(group="chat", names=["refund"], query="give the status back")[1][0] == "mcp__pay__refund"
    assert not _search()[0].ok


def test_openai_loads_what_was_found():
    talk, (schemas, _) = _talk(names=["refund"]), encode_tools(ALL, lookup=CLIENT)
    adapter = ResponsesAdapter(str)
    assert adapter.encode_tools(schemas)[1]["type"] == "tool_search"
    *_, call, output = adapter.encode_input(talk, lookup=True)
    assert (call["type"], call["execution"], call["arguments"]) == ("tool_search_call", "client", {"names": ["refund"]})
    assert output["type"] == "tool_search_output" and output["call_id"] == call["call_id"]
    assert [tool["name"] for tool in output["tools"]] == ["mcp__pay__refund"] and "text" in output["tools"][0]["parameters"]["properties"]


def test_a_search_is_replayed_the_way_the_request_makes_them():
    done = ResponsesAdapter(str).decode_response({"status": "completed", "output": [
        {"type": "tool_search_call", "execution": "client", "call_id": "c1", "arguments": {"query": "refund"}}]})
    assert done.finish_reason == "tool_calls" and json.loads(done.tool_calls[0]["function"]["arguments"]) == {"query": "refund"}
    talk = _talk(query="refund")
    talk[2] = {"role": "assistant", "content": "", "tool_calls": done.tool_calls, "provider_state": done.provider_state}
    adapter = ResponsesAdapter(str)
    assert [item.get("type") for item in adapter.encode_input(talk, lookup=True)][-2:] == ["tool_search_call", "tool_search_output"]
    assert [item.get("type") for item in adapter.encode_input(talk)][-2:] == ["function_call", "function_call_output"]


def test_claude_loads_it_by_name():
    schemas, _ = encode_tools(ALL, lookup=REFERENCE)
    adapter = MessagesAdapter(str)
    tools = adapter.encode_tools(schemas)
    assert [tool["name"] for tool in tools if not tool.get("defer_loading")] == ["read", "tool_search"] and len(tools) == 6
    _, turns = adapter.encode_request(_talk(names=["refund"]), tools=tools)
    assert turns[-1]["content"][0]["content"] == [{"type": "tool_reference", "tool_name": "mcp__pay__refund"}]
    # A server that is gone took its definitions along; the API refuses a name without one.
    _, turns = adapter.encode_request(_talk(names=["refund"]), tools=tools[:2])
    assert isinstance(turns[-1]["content"][0]["content"], str)
    # The mark for the cache goes on a tool that is not held back.
    adapter.encode_request([{"role": "user", "content": "hi"}], tools=tools)
    assert "cache_control" in tools[1] and "cache_control" not in tools[-1]


def test_what_is_held_back_does_not_count_and_is_shown_apart():
    schemas, _ = encode_tools(ALL, lookup=REFERENCE)
    assert estimate_tools_tokens(schemas) == estimate_tools_tokens(schemas[:2])
    records = [MessageRecord(id=str(index), message=message, source="") for index, message in enumerate(_talk(names=["refund"]))]
    view = ContextBuilder(ContextCompactor()).build(records, tools=schemas)
    sent = SentRequest({"transport": "messages", "tools_lookup": True})
    report = classify_context(view, detail=True, sent=sent)
    tools = next(entry for entry in report["categories"] if entry["id"] == "tool_schemas")
    assert [(item["key"], item["tokens"], item["count"]) for item in tools["items"] if item.get("key") == "tools_held"] == [("tools_held", 0, 4)]
    assert len(sent.body(view.messages, view.tools)["tools"]) == 6
    output = next(entry for entry in report["categories"] if entry["id"] == "tool_output")["items"][0]
    assert json.loads(output["content"]) == [{"type": "tool_reference", "tool_name": "mcp__pay__refund"}]


def test_for_others_a_found_tool_is_listed():
    schemas, _ = encode_tools(ALL, lookup=REFERENCE)
    _, tools = without_lookup(_talk(names=["refund"]), schemas)
    assert [tool["name"] for tool in tools] == ["read", "tool_search", "mcp__pay__refund"] and "lookup" not in tools[1]


def test_parameters_openai_would_refuse_are_said_in_words():
    odd = {"name": "x", "description": "Do it.", "parameters": {"anyOf": [{"required": ["a"]}], "properties": {"a": {}}}}
    fitted = loadable(odd)
    assert fitted["parameters"] == {"type": "object", "properties": {"a": {}}} and "anyOf" in fitted["description"]


@pytest.mark.parametrize("url,model,transport,way", [
    ("https://api.openai.com/v1", "gpt-6-luna", "responses", CLIENT), ("https://api.openai.com/v1", "gpt-5.3", "responses", ""),
    ("https://api.openai.com/v1", "gpt-6-luna", "chat", ""), ("https://gateway.example/v1", "gpt-6-luna", "responses", ""),
    ("https://api.anthropic.com", "claude-sonnet-4-5", "messages", REFERENCE), ("https://api.anthropic.com", "claude-opus-4-1", "messages", ""),
    ("https://api.siliconflow.cn/v1", "claude-sonnet-5-6", "messages", ""),
])
def test_who_loads_tools(url, model, transport, way):
    assert tool_lookup_way(url, model, transport) == way


def test_a_server_that_connects_later_adds_its_line():
    def follow(before, tools, records):
        return follow_tools(before, records, encode_tools([*tools, SEARCH], lookup=CLIENT)[0], build_system_prompt(tools, lookup=True),
                            way="client", midway=True)

    records = [MessageRecord(id=str(index), message={"role": role, "content": "x"}, source="") for index, role in enumerate(["user", "assistant", "user"])]
    start = follow(None, TOOLS[:3], records[:1])
    later = follow(start, TOOLS[:4], records)
    assert (later.tools, later.prompt) == (start.tools, start.prompt)
    said = later.changes[0].message
    assert "- pay: refund" in said["content"] and "- chat" not in said["content"] and not said["tools_added"]


def test_a_refusal_lists_what_was_found_from_then_on():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        official = any(tool["type"] == "tool_search" for tool in bodies[-1]["tools"])
        return httpx.Response(400, json={"error": {"message": "Unknown tool type tool_search" if official else "enough"}})

    host = "https://api.openai.com/v1"
    client = LLMClient(host, "test-key", "gpt-6-luna", max_attempts=1, transport="responses")
    client.client.close()
    client.client = OpenAI(base_url=host, api_key="test-key", max_retries=0,
                           http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert client.tool_lookup == CLIENT
    talk, told = _talk(names=["refund"]), []
    schemas, _ = encode_tools(ALL, lookup=CLIENT)
    with pytest.raises(Exception, match="enough"):
        list(client(ModelRequest(messages=tuple(talk), tools=tuple(schemas), metadata={"on_sent": told.append})))
    client.client.close()
    assert client.tool_lookup == "" and [tool["name"] for tool in bodies[1]["tools"]] == ["read", "tool_search", "mcp__pay__refund"]
    for body, described in zip(bodies, told, strict=True):
        shown = SentRequest(described).body(talk, schemas)
        assert (shown["input"], shown["tools"]) == (body["input"], body["tools"])
