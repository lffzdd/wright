"""A reply that puts one tool's arguments under another tool's name."""

from __future__ import annotations

from dataclasses import replace

from tests.responses import response
from tests.test_compaction import ScriptLLM
from wright.application.agent.parse import parse_turn, rename_call
from wright.application.composition.agent_factory import create_agent
from wright.domain.model.session import Session
from wright.infrastructure.tools.command.command import execute_command_tool
from wright.infrastructure.tools.file import read_file_tool


def test_the_right_tool_runs_and_the_model_sees_that_it_called_it(tmp_path):
    (tmp_path / "a.txt").write_text("hello\n", encoding="utf-8")
    llm = ScriptLLM([response(calls=[{"id": "c1", "name": "shell", "arguments": {"file": "a.txt"}}]), response(content="done")])
    session = Session.create("misnamed", tmp_path)
    assert create_agent(llm, [execute_command_tool, read_file_tool], session).run("read it") == "done"

    calls, result = llm.seen_messages[1][-2:]
    assert [call["function"]["name"] for call in calls["tool_calls"]] == ["read"]
    assert "hello" in result["content"]
    assert session.tool_executions["c1"].call.name == "read"


def test_what_goes_back_to_the_provider_names_the_right_tool_too():
    ours = response(calls=[{"id": "c1", "name": "shell", "arguments": {"file": "a"}}, {"id": "c2", "name": "shell", "arguments": {"command": "ls"}}])
    for state in (
        {"responses_output": [{"type": "function_call", "id": "fc_1", "call_id": "c1", "name": "shell"},
                              {"type": "function_call", "id": "fc_2", "call_id": "c2", "name": "shell"}]},
        {"anthropic_content": [{"type": "tool_use", "id": "c1", "name": "shell"}, {"type": "tool_use", "id": "c2", "name": "shell"}]},
    ):
        original = str(state)
        turn = parse_turn(replace(ours, provider_state=state))
        rename_call(turn, turn.tool_calls[0], "read", "read")
        [items] = turn.assistant_message["provider_state"].values()
        assert [item["name"] for item in items] == ["read", "shell"]
        assert [call["name"] for call in turn.parsed["tool_calls"]] == ["read", "shell"]
        assert str(state) == original
