"""How a tool result looks in a request."""

from __future__ import annotations

import json

import pytest

from wright.domain.model.llm.anthropic_adapter import MessagesAdapter
from wright.domain.model.llm.model_adapters import ChatAdapter, ResponsesAdapter
from wright.domain.model.llm.tool_text import BELOW, result_text

CODE = 'def f():\n\treturn "a\\b"\n' * 5
RESULT = json.dumps({"ok": True, "data": {"path": "a.py", "content": CODE, "note": "x\ny"}})


def test_the_long_text_follows_the_rest_as_it_is():
    head, _, text = result_text(RESULT).partition("\n")
    assert text == CODE
    assert json.loads(head) == {"ok": True, "data": {"path": "a.py", "content": BELOW, "note": "x\ny"}}


@pytest.mark.parametrize("content", [
    "plain words", "{not json", json.dumps({"data": {"a": CODE}}), json.dumps({"ok": False, "err": "no\n"}),
    json.dumps({"ok": True, "data": {"content": "one\ntwo"}}), json.dumps({"ok": True, "data": [CODE]}), "", None, ["part"],
])
def test_everything_else_stays_as_it_was(content):
    assert result_text(content) == content


MESSAGES = [
    {"role": "user", "content": "go"},
    {"role": "assistant", "content": "", "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "read", "arguments": "{}"}}]},
    {"role": "tool", "tool_call_id": "c1", "content": RESULT},
]


@pytest.mark.parametrize("encode", [
    lambda: ChatAdapter(str).encode_messages(MESSAGES), lambda: ResponsesAdapter(str).encode_input(MESSAGES),
    lambda: MessagesAdapter(str).encode_request(MESSAGES),
])
def test_every_way_of_sending_has_it_plain(encode):
    before = json.dumps(MESSAGES)
    sent = encode()

    def strings(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for item in value.values():
                yield from strings(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                yield from strings(item)

    assert result_text(RESULT) in list(strings(sent)) and json.dumps(MESSAGES) == before
