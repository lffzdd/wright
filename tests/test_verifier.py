from tests.responses import event, response
from wright.application.composition.agent_factory import create_agent
from wright.application.lifecycle import HookRegistration, LifecycleManager
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolAccess, ToolResult
from wright.domain.model.tool_definition import Tool
from wright.domain.policy.verifier import Verifier
from wright.infrastructure.tools.plan_tools import update_plan_tool
from wright.interfaces.i18n import format_issues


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


def test_incomplete_plan_blocks_final_and_returns_to_agent_loop(tmp_path):
    session = Session.create("goal", tmp_path)
    session.plan_manager.apply_steps([{"title": "implement", "status": "pending"}], objective="deliver")
    llm = ScriptLLM([
        _final("done too early"),
        _tool("update_plan", {"steps": [{"title": "implement", "status": "completed"}]}),
        _final("really done"),
    ])
    agent = create_agent(
        llm,
        [update_plan_tool],
        session,
        verifier=Verifier(),
    )

    result = agent.run("finish it", max_steps=4)

    assert result == "really done"
    assert session.plan_manager.status == "completed"
    final_turns = [turn for turn in session.turns if turn.route == "final"]
    assert final_turns[0].verification.approved is False
    assert final_turns[0].verification.issues[0]["code"] == "plan_incomplete"
    assert final_turns[1].verification.approved is True
    assert any(
        "verification_feedback" in str(message.get("content", ""))
        for message in llm.messages[1]
    )


def test_a_step_at_work_is_done_when_the_answer_is_given(tmp_path):
    """Sending it back only made the model tick the step and say the same answer again."""
    session = Session.create("goal", tmp_path)
    llm = ScriptLLM([
        _tool("update_plan", {"objective": "deliver", "steps": [
            {"title": "implement", "status": "completed"}, {"title": "test", "status": "in_progress"},
        ]}),
        _final("all of it works"),
    ])
    agent = create_agent(llm, [update_plan_tool], session, verifier=Verifier())

    assert agent.run("finish it", max_steps=4) == "all of it works"
    assert len(llm.messages) == 2
    assert [step.status for step in session.plan_manager.steps] == ["completed", "completed"]
    assert session.plan_manager.steps[1].ended_at is not None


def test_a_step_at_work_beside_one_never_started_is_sent_back(tmp_path):
    session = Session.create("goal", tmp_path)
    session.plan_manager.apply_steps(
        [{"title": "implement", "status": "in_progress"}, {"title": "test", "status": "pending"}], objective="deliver",
    )

    found = Verifier().verify(session, "done")

    assert not found.approved and found.issues[0].params == {"steps": "test"}
    assert "test" in format_issues(found.issues)


def test_a_step_that_waits_for_a_subagent_stays_open(tmp_path):
    session = Session.create("goal", tmp_path)
    session.begin_user_turn("goal")
    session.control_plane.begin_task(
        root_turn_id=session.agent_root_turn_id, parent_id=None, tool_call_id="call_agent", depth=1, task="look", requested_steps=5,
    )
    llm = ScriptLLM([
        _tool("update_plan", {"objective": "look", "steps": [{"title": "review", "status": "in_progress"}]}),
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


def test_verifier_and_stop_hook_retries_are_independent(tmp_path):
    session = Session.create("goal", tmp_path)
    session.plan_manager.apply_steps([{"title": "implement", "status": "pending"}], objective="deliver")
    main_llm = ScriptLLM([
        _final("too early"),
        _tool("update_plan", {"steps": [{"title": "implement", "status": "completed"}]}),
        _final("second"),
        _final("third"),
    ])

    def stop_hook(event):
        payload = event.payload
        if payload.get("status") != "completed":
            return None
        if payload.get("final_answer") == "second":
            return {"decision": "deny", "reason": "hook wants more"}
        return None

    lifecycle = LifecycleManager("session")
    lifecycle.register(HookRegistration(
        event="agent_stop", name="completion-gate", callback=stop_hook
    ))
    agent = create_agent(
        main_llm,
        [update_plan_tool],
        session,
        verifier=Verifier(),
        lifecycle=lifecycle,
        max_verification_retries=2,
    )

    result = agent.run("verify the project", max_steps=5)

    assert result == "third"
    assert session.current_run_status() == "completed"
    finals = [turn for turn in session.turns if turn.route == "final"]
    assert finals[0].verification.approved is False
    assert finals[0].verification.issues[0]["code"] == "plan_incomplete"
    assert finals[1].verification.approved is True
    assert finals[2].verification.approved is True


def test_blocked_plan_may_end_the_turn(tmp_path):
    from wright.domain.policy.verifier import Verifier

    session = Session.create("goal", tmp_path)
    session.plan_manager.apply_steps(
        [{"title": "deploy", "status": "blocked", "note": "needs credentials"},
         {"title": "verify", "status": "pending"}],
        objective="ship",
    )

    assert Verifier().verify(session, "blocked on credentials").approved


def test_plan_carried_from_an_earlier_turn_does_not_block_until_updated(tmp_path):
    from wright.domain.policy.verifier import Verifier

    session = Session.create("goal", tmp_path)
    session.plan_manager.apply_steps(
        [{"title": "implement", "status": "in_progress"}, {"title": "test", "status": "pending"}], objective="deliver",
    )
    session.plan_manager.begin_turn()

    assert Verifier().verify(session, "answered a side question").approved

    session.plan_manager.apply_steps([{"title": "implement", "status": "in_progress"}])
    assert not Verifier().verify(session, "too early").approved
