from tests.responses import event, response
from wright.application.composition.agent_factory import create_agent
from wright.application.lifecycle import HookRegistration, LifecycleManager
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolCall, ToolResult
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


def test_structural_verifier_does_not_add_llm_turns_on_chat(tmp_path):
    llm = ScriptLLM([_final("hello")])
    session = Session.create("?", tmp_path)
    agent = create_agent(llm, [], session, verifier=Verifier())

    assert agent.run("?") == "hello"
    assert len(llm.messages) == 1
    assert session.turns[0].verification.approved is True


def test_verifier_restats_successful_file_artifacts(tmp_path):
    session = Session.create("goal", tmp_path)
    session.begin_user_turn("write artifact")
    call = ToolCall(
        "write", {"file": "missing.txt", "content": "data"}, "c1"
    )
    session.record_assistant_turn(
        "tool call",
        {"tool_calls": []},
        "tool_calls",
        [call],
    )
    session.record_tool_execution("c1", ToolResult.success({"file": "missing.txt"}))

    result = Verifier().verify(session, "created missing.txt")

    assert result.approved is False
    assert result.issues[0].code == "artifact_missing"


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
    session.plan_manager.apply_steps([{"title": "implement", "status": "in_progress"}], objective="deliver")
    session.plan_manager.begin_turn()

    assert Verifier().verify(session, "answered a side question").approved

    session.plan_manager.apply_steps([{"title": "implement", "status": "in_progress"}])
    assert not Verifier().verify(session, "too early").approved


def test_a_file_written_outside_the_workspace_counts_when_it_is_there(tmp_path):
    workspace, elsewhere = tmp_path / "work", tmp_path / "temporary"
    workspace.mkdir()
    elsewhere.mkdir()
    session = Session.create("goal", workspace)
    target = elsewhere / "note.txt"
    session.begin_user_turn("write a note")
    call = ToolCall("write", {"file": str(target), "content": "x"}, "w1")
    session.record_assistant_turn("tool call", {"tool_calls": []}, "tool_calls", [call])
    session.record_tool_execution("w1", ToolResult.success({"file": str(target)}))
    assert Verifier().verify(session, "done").issues[0].code == "artifact_missing"
    target.write_text("x")
    assert Verifier().verify(session, "done").approved
