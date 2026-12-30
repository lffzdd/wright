from tests.responses import event, response
from wright.application.composition.agent_factory import create_agent
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolAccess, ToolResult
from wright.domain.model.tool_definition import Tool
from wright.domain.policy.verifier import Verifier
from wright.infrastructure.tools.plan_tools import update_plan_tool


def _final(answer):
    return response(content=answer, calls=[])


def _tool(name, arguments):
    return response(content=None, calls=[{"name": name, "arguments": arguments}])


class ScriptLLM:
    context_limit = 128_000

    def __init__(self, responses):
        self.responses = list(responses)
        self.messages = []

    def __call__(self, messages, **kwargs):
        self.messages.append(list(messages))
        yield event(self.responses.pop(0))


def test_a_step_at_work_is_done_when_the_answer_is_given(tmp_path):
    """Sending it back only made the model tick the step and say the same answer again."""
    session = Session.create("goal", tmp_path)
    llm = ScriptLLM([
        _tool("update_plan", {"steps": [
            {"title": "implement", "status": "completed"}, {"title": "test", "status": "in_progress"},
        ]}),
        _final("all of it works"),
    ])
    agent = create_agent(llm, [update_plan_tool], session, verifier=Verifier())

    assert agent.run("finish it", max_steps=4) == "all of it works"
    assert len(llm.messages) == 2
    assert [step.status for step in session.plan_manager.steps] == ["completed", "completed"]
    assert session.plan_manager.steps[1].ended_at is not None


def test_a_step_that_waits_for_a_subagent_stays_open(tmp_path):
    session = Session.create("goal", tmp_path)
    session.begin_user_turn("goal")
    session.control_plane.begin_task(
        root_turn_id=session.agent_root_turn_id, parent_id=None, tool_call_id="call_agent", depth=1, task="look", requested_steps=5,
    )
    llm = ScriptLLM([
        _tool("update_plan", {"steps": [{"title": "review", "status": "in_progress"}]}),
        _final("the review runs, I report when it ends"),
    ])
    agent = create_agent(llm, [update_plan_tool], session, verifier=Verifier())

    assert agent.run("review it", max_steps=4)
    assert session.plan_manager.status == "in_progress"


def test_structural_verifier_does_not_add_llm_turns_on_chat(tmp_path):
    llm = ScriptLLM([_final("hello")])
    session = Session.create("?", tmp_path)
    agent = create_agent(llm, [], session, verifier=Verifier())

    assert agent.run("?") == "hello"
    assert len(llm.messages) == 1
    assert session.turns[0].verification.approved is True


def test_a_scratch_file_the_agent_removed_again_does_not_hold_back_the_answer(tmp_path):
    scratch = tmp_path / "repro.py"

    def tool(name, call):
        return Tool(
            name=name, description="d", parameters={"type": "object", "properties": {"file": {"type": "string"}}},
            call=lambda _args, _runtime: ToolResult.success(str(call())),
            access_descriptor=lambda _args: ToolAccess(frozenset({"plan_update"}), subject="", reason="test"),
        )

    llm = ScriptLLM([_tool("write", {"file": "repro.py"}), _tool("remove", {}), _final("found it")])
    tools = [tool("write", lambda: scratch.write_text("print(1)")), tool("remove", scratch.unlink)]
    session = Session.create("goal", tmp_path)
    agent = create_agent(llm, tools, session, verifier=Verifier())

    assert agent.run("find the bug", max_steps=6) == "found it"
    assert [item.status for item in session.tool_executions.values()] == ["succeeded", "succeeded"]


def test_a_step_left_unticked_does_not_hold_the_answer_back(tmp_path):
    session = Session.create("goal", tmp_path)
    llm = ScriptLLM([
        _tool("update_plan", {"steps": [
            {"title": "implement", "status": "completed"}, {"title": "test", "status": "pending"},
        ]}),
        _final("all done"),
    ])
    agent = create_agent(llm, [update_plan_tool], session, verifier=Verifier())

    assert agent.run("finish it", max_steps=4) == "all done"
    assert len(llm.messages) == 2
