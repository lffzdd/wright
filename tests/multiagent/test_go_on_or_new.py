"""Whether the main agent goes on with a subagent it has or starts another: what it is told, and that both work."""

from tests.multiagent.test_go_on import Desk, RecordingLLM, words, workspace  # noqa: F401
from tests.multiagent.test_integration import _final
from wright.application.agent import build_agent_tools
from wright.application.agent.compact_carry import carried_over
from wright.application.execution.agent_operations import agent_completion_notice
from wright.application.tool_execution.validation import validate_model_call
from wright.domain.model.agent.control import AgentControlPlane


def test_going_on_answers_in_the_same_reply(workspace):  # noqa: F811
    llm = RecordingLLM([_final("it adds"), _final("no tests")])
    desk = Desk(workspace, llm)
    desk.session.begin_user_turn("first")
    first = desk.call("spawn_agent", task="explain add", title="Explain add").data

    again = desk.call("spawn_agent", "call_2", agent_task_id=first["agent_task_id"], task="has it tests?", title="Look for tests")

    assert (again.data["agent_task_id"], again.data["status"], again.data["result"], again.data["round"]) == (
        first["agent_task_id"], "completed", "no tests", 2)
    assert any("explain add" in text for text in words(llm.requests[-1]))
    record = desk.session.control_plane.get(first["agent_task_id"])
    assert (record.title, record.tool_call_id) == ("Look for tests", "call_1")
    desk.close()


def test_a_model_that_writes_new_gets_a_new_one(workspace):  # noqa: F811
    desk = Desk(workspace, RecordingLLM([_final("a"), _final("b")]))
    desk.session.begin_user_turn("first")
    ids = [desk.call("spawn_agent", f"call_{at}", task="t", agent_task_id=said).data["agent_task_id"] for at, said in enumerate(("new", ""))]
    assert len(set(ids)) == 2
    desk.close()


def test_every_result_says_how_it_goes_on(workspace):  # noqa: F811
    desk = Desk(workspace, RecordingLLM([_final("a")]))
    desk.session.begin_user_turn("first")
    done = desk.call("spawn_agent", task="t").data
    plane = desk.session.control_plane
    assert f'agent_task_id "{done["agent_task_id"]}"' in done["go_on"] and '"new"' in done["go_on"]
    assert agent_completion_notice(plane, done["agent_task_id"])["task"]["go_on"] == done["go_on"]
    record = plane._tasks[done["agent_task_id"]]
    record.agent, record.preset = "Writer", True
    kept = AgentControlPlane.from_snapshot(plane.snapshot())
    # One rule for both: a preset is not the only one for all work of its kind.
    assert agent_completion_notice(kept, record.id)["task"]["go_on"] == done["go_on"]
    desk.close()


def test_a_model_has_to_say_which(workspace):  # noqa: F811
    """Told that it may be left out, real models started a new one for a plain follow-up."""
    tool = next(tool for tool in build_agent_tools(RecordingLLM([]), []) if tool.name == "spawn_agent")
    assert "agent_task_id" in validate_model_call(tool, {"task": "and tomorrow?"}).err
    assert validate_model_call(tool, {"agent_task_id": "new", "task": "today"}) is None


def test_a_summary_does_not_lose_who_there_is(workspace):  # noqa: F811
    desk = Desk(workspace, RecordingLLM([_final("a")]))
    assert "<subagents>" not in carried_over(desk.session, 100_000)
    desk.session.begin_user_turn("first")
    task_id = desk.call("spawn_agent", task="explain add", title="Explain add").data["agent_task_id"]
    assert f"{task_id}: Explain add - explain add" in carried_over(desk.session, 100_000)
    # Nothing is left for it to go on from.
    desk.session.control_plane._transcripts.clear()
    assert "<subagents>" not in carried_over(desk.session, 100_000)
    desk.close()
