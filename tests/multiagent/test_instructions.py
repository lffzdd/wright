"""Subagents work by the project's instructions too."""

import pytest

from tests.responses import event, response
from tests.runtime_helpers import tool_runtime_for_session
from wright.application.agent import make_spawn_agent_tool
from wright.application.execution.services import RuntimeServices
from wright.domain.model.session import Session
from wright.infrastructure.storage.project_instructions import ProjectInstructions


@pytest.mark.parametrize("told", [True, False])
def test_a_subagent_and_its_own_subagent_get_the_instructions_unless_the_block_is_off(tmp_path, told):
    (tmp_path / "AGENTS.md").write_text("Use tabs.", encoding="utf-8")
    prompts = []

    class Model:
        context_limit = 128_000

        def __call__(self, messages, **kwargs):
            prompts.append(messages[0]["content"])
            if len(prompts) == 1:
                yield event(response(calls=[{"id": "c1", "name": "spawn_agent", "arguments": {"agent_task_id": "new", "task": "deeper"}}]))
            else:
                yield event(response(content="done", calls=[]))

    session = Session.create("root", tmp_path)
    session.begin_user_turn("root")
    session.project_instructions = told
    runtime = tool_runtime_for_session(
        session, tool_name="spawn_agent", tool_call_id="call_1", workspace_dir=tmp_path, cwd_provider=session.get_cwd,
        services=RuntimeServices(read_instructions=ProjectInstructions()),
    )
    spawn = make_spawn_agent_tool(Model(), [], max_depth=2, render_subagents=False)

    assert spawn.call({"task": "work"}, runtime).ok
    assert len(prompts) == 3
    assert ["Use tabs." in prompt for prompt in prompts] == [told] * 3
