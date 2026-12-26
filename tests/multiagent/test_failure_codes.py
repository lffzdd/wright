"""A subagent's common failure: English for the model, a code for the person."""

from __future__ import annotations

import io
import json
from types import SimpleNamespace

import httpx
import openai
import pytest
from rich.console import Console

from tests.multiagent.test_integration import ScriptLLM, _final
from tests.runtime_helpers import tool_runtime_for_session
from wright.application.agent import make_spawn_agent_tool
from wright.application.session.directory import SessionDirectory
from wright.application.tool_execution.agent_tools import (
    agent_execution_view,
    public_agent_tree,
)
from wright.application.workspace.timeline import project_subagents
from wright.domain.model.agent.control import AgentControlPlane
from wright.domain.model.session import Session
from wright.interfaces.acp.updates import result_content
from wright.interfaces.cli.console_renderer import ConsoleRenderer
from wright.interfaces.i18n import set_locale
from wright.interfaces.tui.blocks import SubagentBlock
from wright.interfaces.tui.format import _tool_body
from wright.interfaces.tui.renderer import TUIRenderer

SECRET = "SECRET-key-1"
SAID = "厂商拒绝了 local/child 的 Key"


class RefusedLLM:
    model = "local/child"
    context_limit = 128_000

    def __call__(self, *_args, **_kwargs):
        message = f"Incorrect API key provided: {SECRET}"
        request = httpx.Request("POST", "https://api.example.test/v1/chat/completions")
        raise openai.APIStatusError(
            message, response=httpx.Response(401, request=request), body={"error": {"message": message}},
        )
        yield


def _spawn(tmp_path, llm):
    session = Session.create("root", tmp_path)
    session.begin_user_turn("root")
    spawn = make_spawn_agent_tool(llm, [], max_depth=1, render_subagents=False)
    runtime = tool_runtime_for_session(
        session, tool_name="spawn_agent", tool_call_id="call_1", workspace_dir=tmp_path, cwd_provider=session.get_cwd,
    )
    events: list[dict] = []
    runtime.emit_progress = events.append
    return session, spawn.call({"task": "explain add"}, runtime), events


@pytest.fixture
def failed(tmp_path):
    set_locale("zh-CN")
    return _spawn(tmp_path, RefusedLLM())


def _render(renderable) -> str:
    console = Console(file=io.StringIO(), width=300)
    console.print(renderable)
    return console.file.getvalue()


def test_the_model_reads_the_same_english_and_no_code(failed):
    session, result, _events = failed
    assert not result.ok
    assert result.err == "Child Agent did not finish (status=failed, steps=0/200)"
    [record] = session.control_plane._tasks.values()
    tree = public_agent_tree(session.control_plane.tree(None))
    seen = json.dumps([result.to_model_dict(), agent_execution_view(record), tree])
    assert "error_code" not in seen and "key_refused" not in seen and SECRET not in seen


def test_every_interface_explains_it_in_its_language(failed):
    session, result, events = failed
    call = SimpleNamespace(id="call_1", name="spawn_agent", arguments={"task": "explain add"})
    [card] = project_subagents(session)
    assert (card["error_code"], card["error_params"]) == ("error.key_refused", {"model": "local/child"})
    assert events[-1]["error_code"] == "error.key_refused"

    assert SAID in _render(SubagentBlock(events[-1])._body.content)
    tui = TUIRenderer()
    tui.on_agent_event(events[-1])
    tui.on_tool_result(call, result)
    assert SAID in tui.notices[-1] and SAID in _render(_tool_body(tui.tools[-1]))

    console = ConsoleRenderer()
    console._console = Console(file=io.StringIO(), width=300)
    console.on_agent_event(events[-1])
    console.on_tool_result(call, result)
    assert console._console.file.getvalue().count(SAID) == 2

    editor = json.dumps(result_content("spawn_agent", {}, result.to_dict(), session.workspace_dir), ensure_ascii=False)
    assert SAID in editor
    assert SECRET not in json.dumps([events, card, result.to_dict()]) + editor + "".join(tui.notices)


def test_the_code_is_saved_with_the_session_and_older_sessions_load(failed, tmp_path):
    session, _result, _events = failed
    directory = SessionDirectory(tmp_path)
    directory.checkpoints.save(session)
    [card] = project_subagents(directory.checkpoints.load(session.session_id))
    assert (card["error_code"], card["error_params"]) == ("error.key_refused", {"model": "local/child"})

    older = session.control_plane.snapshot()
    for row in older["tasks"]:
        del row["error_code"], row["error_params"]
    [record] = AgentControlPlane.from_snapshot(older).tree(None)
    assert record["error"].startswith("Child Agent did not finish") and record["error_code"] == ""


def test_other_ends_carry_no_code(tmp_path):
    session, result, events = _spawn(tmp_path, ScriptLLM([_final("done")]))
    assert result.ok and result.display is None
    assert events[-1]["error_code"] == "" and "error_code" not in project_subagents(session)[0]
    set_locale("en")
    odd = {"status": "failed", "error": "odd reason", "task_id": "a", "depth": 1}
    assert "odd reason" in _render(SubagentBlock(odd)._body.content)
    assert "odd reason" not in _render(SubagentBlock({**odd, "status": "cancelled"})._body.content)
