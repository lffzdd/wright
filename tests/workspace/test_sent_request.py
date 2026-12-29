"""The full-request view shows what the model client really sends."""

import json
from types import SimpleNamespace

import httpx
import pytest
from openai import OpenAI

from wright.application.workspace.context_usage import classify_context, context_detail
from wright.application.workspace.sent_request import SentRequest
from wright.domain.model.llm import ModelRequest
from wright.domain.prompt import system_prompt_parts
from wright.infrastructure.llm.llm import LLMClient

CALL = {"id": "c1", "type": "function", "function": {"name": "read", "arguments": '{"path": "a.py"}'}}
RESULT = json.dumps({"ok": True, "data": "one\ntwo"})
TOOL = {"name": "read", "description": "Read a file", "parameters": {"type": "object", "properties": {}}}
MESSAGES = (
    {"role": "system", "content": "You are helpful."},
    {"role": "user", "content": "hello", "parts": [{"type": "text", "text": "hello"}]},
    {"role": "assistant", "content": "Reading.", "tool_calls": [CALL]},
    {"role": "tool", "tool_call_id": "c1", "content": RESULT},
)


def _client(transport, handler, **options):
    host = "https://api.anthropic.com" if transport == "messages" else "https://api.openai.com/v1"
    client = LLMClient(host, "test-key", "gpt-6-luna", max_attempts=1, transport=transport, **options)
    web = httpx.Client(transport=httpx.MockTransport(handler))
    if transport == "messages":
        client.client.close()
        client.client = SimpleNamespace(close=lambda: None)
    else:
        client.client.close()
        client.client = OpenAI(base_url=host, api_key="test-key", http_client=web)
    client.reasoning_effort = "high"
    return client


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("transport", ["chat", "responses"])
def test_the_copied_request_is_the_body_that_goes_out(transport, stream):
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(400, json={"error": {"message": "enough"}})

    client = _client(transport, handler, stream=stream)
    told = []
    request = ModelRequest(
        messages=MESSAGES, tools=(TOOL,), metadata={"cache_key": "session-1", "on_sent": told.append},
    )
    described = client.describe_request(request)
    with pytest.raises(Exception, match="enough"):
        list(client(request))
    client.client.close()
    assert told == [described]
    # It is kept as JSON in the request log.
    kept = SentRequest(json.loads(json.dumps(described)))
    assert kept.body(MESSAGES, [TOOL]) == bodies[0]
    assert "test-key" not in json.dumps(described) and "extra_headers" not in described["params"]


def test_the_copied_request_is_what_the_messages_client_is_given(monkeypatch):
    client = LLMClient("https://api.anthropic.com", "test-key", "claude-opus-5-6", transport="messages", max_attempts=1)
    given = []
    monkeypatch.setattr(
        client._messages_client(), "call", lambda adapter, params, stream: (given.append(params), iter(()))[1],
    )
    request = ModelRequest(messages=MESSAGES, tools=(TOOL,), cache_breakpoints=(2, 4))
    list(client(request))
    assert SentRequest(client.describe_request(request)).body(MESSAGES, [TOOL]) == given[0]


def _items(transport, messages=MESSAGES, tools=(TOOL,), **described):
    view = SimpleNamespace(
        entries=[SimpleNamespace(message=message, source="history") for message in messages], tools=tools,
        tool_schema_tokens=10, output_reserve_tokens=0,
    )
    sent = SentRequest({"transport": transport, **described})
    return context_detail(classify_context(view, detail=True, sent=sent))["items"]


@pytest.mark.parametrize(("transport", "frames"), [
    ("chat", [
        "role: system", "role: user", "role: assistant",
        "role: assistant · tool_calls · id: c1 · type: function · name: read", "role: tool · tool_call_id: c1",
    ]),
    ("responses", [
        "role: developer · type: input_text", "role: user · type: input_text", "role: assistant",
        "type: function_call · call_id: c1 · name: read", "type: function_call_output · call_id: c1",
    ]),
    ("messages", [
        "system · type: text", "role: user · type: text", "role: assistant · type: text",
        "role: assistant · type: tool_use · id: c1 · name: read", "role: user · type: tool_result · tool_use_id: c1",
    ]),
])
def test_every_item_is_shown_with_what_is_around_it(transport, frames):
    items = _items(transport)
    assert [item["frame"] for item in items if "frame" in item] == frames
    schema = json.loads(next(item for item in items if item["category"] == "tool_schemas")["content"])
    assert schema == SentRequest({"transport": transport}).tools([TOOL])[0]
    assert items[-1]["content"] == RESULT
    assert next(item for item in items if item["category"] == "tool_calls")["content"] == '{"path": "a.py"}'


def test_reasoning_is_shown_as_it_goes_back_or_said_not_to():
    kept = {"type": "reasoning", "summary": [], "encrypted_content": "x" * 5000}
    reply = {
        "role": "assistant", "content": "Done.",
        "provider_state": {"responses_output": [kept, {"type": "message", "role": "assistant", "content": []}]},
    }
    sealed, text = _items("responses", [reply], ())
    assert (sealed["key"], sealed["tokens"]) == ("sealed_reasoning", 0)
    assert "5,000 characters" in sealed["content"] and "xxx" not in sealed["content"]
    assert text["frame"] == "type: message · role: assistant"

    plain = {"role": "assistant", "content": "Done.", "reasoning_content": "Let me think."}
    assert "unsent" not in _items("chat", [plain], ())[0]
    # Another provider's thinking does not go along.
    assert _items("responses", [plain], ())[0]["unsent"] is True


def test_pictures_are_named_and_left_out_for_a_model_without_eyes():
    look = {"role": "user", "content": "look", "parts": [
        {"type": "text", "text": "look"}, {"type": "image", "attachment_id": "att_1"},
    ]}
    shot = {"role": "tool", "tool_call_id": "c1", "content": json.dumps({
        "ok": True, "artifacts": [{"id": "art_1", "media_type": "image/png", "call_id": "c1"}],
    })}
    pictures = [item["pictures"] for item in _items("chat", [look, shot], ()) if "pictures" in item]
    assert pictures[0] == [{"attachment": "att_1"}]
    assert [item.get("frame") for item in _items("chat", [look], ())] == ["role: user", "type: image_url"]
    assert pictures[1][0]["artifact"] == "art_1" and "from call c1" in pictures[1][0]["text"]
    body = json.dumps(SentRequest({"transport": "chat"}).body([look, shot], []))
    assert "[image att_1]" in body and "[image art_1]" in body

    blind = _items("chat", [look, shot], (), images=False)
    assert not any("pictures" in item for item in blind)
    assert "[image" not in json.dumps(SentRequest({"transport": "chat", "images": False}).body([look, shot], []))


def test_the_parts_of_a_system_prompt_are_in_order_and_as_written():
    prompt = (
        "You are helpful.\n\nAlways available: read.\n\nBe brief.\n\nPrefer edit over write.\n\n"
        "# Project instructions\n\n<project-instructions>\n- a\n\n    indented\n</project-instructions>\n\n# Skills\n\n- b"
    )
    parts = system_prompt_parts(prompt)
    assert [name for name, _ in parts] == ["role", "tools", "rules", "tools", "Project instructions", "Skills"]
    assert "\n\n".join(text for _, text in parts) == prompt
    items = _items("chat", [{"role": "system", "content": prompt}], ())
    assert len({item["id"] for item in items}) == len(items)
    # One message, not one for each part.
    assert [item.get("frame") for item in items] == ["role: system", None, None, None, None, None]
