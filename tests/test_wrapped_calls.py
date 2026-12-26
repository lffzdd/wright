"""A reply that puts several calls inside one, as OpenAI's own parallel tool takes them."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from tests.responses import response
from tests.test_compaction import ScriptLLM
from wright.application.agent.parse import unwrap_calls
from wright.application.composition.agent_factory import create_agent
from wright.domain.model.session import Session
from wright.infrastructure.tools.command.command import execute_command_tool
from wright.infrastructure.tools.file import read_file_tool


def wrapped(*uses, name="shell"):
    return response(calls=[{"id": "c1", "name": name, "arguments": {
        "tool_uses": [{"recipient_name": f"functions.{tool}", "parameters": arguments} for tool, arguments in uses],
    }}])


TWO = (("read", {"file": "a.txt"}), ("read", {"file": "b.txt"}))


def test_the_calls_inside_run_and_the_model_sees_them_as_its_own(tmp_path):
    (tmp_path / "a.txt").write_text("first\n", encoding="utf-8")
    (tmp_path / "b.txt").write_text("second\n", encoding="utf-8")
    llm = ScriptLLM([wrapped(*TWO), response(content="done")])
    session = Session.create("wrapped", tmp_path)
    assert create_agent(llm, [execute_command_tool, read_file_tool], session).run("read both") == "done"

    calls, first, second = llm.seen_messages[1][-3:]
    assert [(call["id"], call["function"]["name"]) for call in calls["tool_calls"]] == [("c1", "read"), ("c1_2", "read")]
    assert "first" in first["content"] and "second" in second["content"]
    assert "tool_uses" not in json.dumps(llm.seen_messages[1])


def test_what_goes_back_to_the_provider_holds_the_separate_calls_too():
    thought = {"type": "reasoning", "id": "rs_1"}
    done = replace(wrapped(*TWO), provider_state={
        "responses_output": [thought, {"type": "function_call", "id": "fc_1", "call_id": "c1", "name": "shell", "arguments": "{}"}],
    })
    kept, first, second = unwrap_calls(done, {"shell", "read"}).provider_state["responses_output"]
    assert kept == thought
    assert first == {"type": "function_call", "id": "fc_1", "call_id": "c1", "name": "read", "arguments": '{"file": "a.txt"}'}
    assert second == {"type": "function_call", "call_id": "c1_2", "name": "read", "arguments": '{"file": "b.txt"}'}

    done = replace(done, provider_state={"anthropic_content": [{"type": "tool_use", "id": "c1", "name": "shell", "input": {}}]})
    assert unwrap_calls(done, {"shell", "read"}).provider_state["anthropic_content"] == [
        {"type": "tool_use", "id": "c1", "name": "read", "input": {"file": "a.txt"}},
        {"type": "tool_use", "id": "c1_2", "name": "read", "input": {"file": "b.txt"}},
    ]


@pytest.mark.parametrize("done", [
    wrapped(*TWO, ("launch", {})),
    wrapped(),
    wrapped(*TWO, name="mcp__jobs__run"),
    response(calls=[{"id": "c1", "name": "shell", "arguments": {"tool_uses": ["read"]}}]),
    response(calls=[{"id": "c1", "name": "shell", "arguments": {"command": "ls", "tool_uses": []}}]),
    response(content="nothing to run"),
])
def test_anything_less_clear_is_left_as_it_came(done):
    assert unwrap_calls(done, {"shell", "read"}) is done
