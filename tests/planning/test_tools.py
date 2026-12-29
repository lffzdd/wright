from tests.runtime_helpers import tool_runtime_for_session
from wright.domain.model.session import Session
from wright.infrastructure.tools.plan_tools import plan_tools, update_plan


def _runtime(tmp_path):
    session = Session.create("goal", tmp_path)
    return session, tool_runtime_for_session(session, workspace_dir=tmp_path)


def _steps(*pairs):
    return [{"title": title, "status": status} for title, status in pairs]


def test_one_plan_tool_takes_the_whole_list(tmp_path):
    session, runtime = _runtime(tmp_path)
    assert [tool.name for tool in plan_tools] == ["update_plan"]

    created = update_plan(_steps(("inspect", "in_progress"), ("implement", "pending")), runtime)
    assert created.data == "Plan updated: 0/2 done."
    moved = update_plan(_steps(("inspect", "completed"), ("implement", "in_progress")), runtime)
    assert moved.data == "Plan updated: 1/2 done."
    assert [step["id"] for step in session.plan_manager.snapshot()["steps"]] == ["step_1", "step_2"]


def test_ids_and_notes_that_older_conversations_still_send_are_left_aside(tmp_path):
    session, runtime = _runtime(tmp_path)
    result = plan_tools[0].call({"steps": [
        {"id": "step_7", "title": "a", "status": "completed", "note": "fine"},
    ]}, runtime)
    assert result.ok
    [step] = session.plan_manager.snapshot()["steps"]
    assert (step["id"], step["title"], step["status"], step["note"]) == ("step_1", "a", "completed", "")


def test_sessions_have_isolated_plans(tmp_path):
    first = Session.create("first", tmp_path)
    second = Session.create("second", tmp_path)

    first.plan_manager.apply_steps(_steps(("a", "pending")))

    assert first.plan_manager.has_plan
    assert not second.plan_manager.has_plan


def test_plan_tool_attaches_the_full_plan_for_display_only(tmp_path):
    from wright.domain.model.tool import ToolCall
    from wright.domain.protocol import build_tool_results_messages

    _, runtime = _runtime(tmp_path)
    result = update_plan(_steps(("a", "completed"), ("b", "in_progress")), runtime=runtime)

    assert [(s["id"], s["title"], s["status"]) for s in result.display["steps"]] == [
        ("step_1", "a", "completed"), ("step_2", "b", "in_progress"),
    ]
    assert result.to_dict()["display"] == result.display
    assert "display" not in result.to_model_dict()
    message = build_tool_results_messages([(ToolCall("update_plan", {}, "c1"), result)])[0]
    assert "display" not in message["content"] and "step_2" not in message["content"]


def test_rejected_update_shows_the_unchanged_plan_and_why(tmp_path):
    _, runtime = _runtime(tmp_path)
    update_plan(_steps(("a", "completed"), ("b", "in_progress")), runtime)

    rejected = update_plan([{"title": "b", "status": "done"}], runtime)

    assert not rejected.ok and "Invalid step status" in rejected.err
    assert [(s["id"], s["status"]) for s in rejected.display["steps"]] == [("step_1", "completed"), ("step_2", "in_progress")]
    assert rejected.display["rejected"] == {"code": "plan.bad_status", "params": {}}
    assert "display" not in rejected.to_model_dict()


def test_plan_failures_outside_the_rules_carry_no_display():
    failed = update_plan(_steps(("a", "pending")), runtime=None)

    assert not failed.ok and failed.display is None
