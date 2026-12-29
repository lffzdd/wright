from tests.runtime_helpers import tool_runtime_for_session
from wright.application.execution.services import RuntimeServices
from wright.application.tool_execution.schedule import (
    cancel_schedule_tool,
    create_schedule_tool,
    list_schedules_tool,
    update_schedule_tool,
)
from wright.domain.model.session import Session
from wright.infrastructure.persistence.autonomy_store import AutonomyStore


def _runtime(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    store = AutonomyStore(
        tmp_path / "tasks.sqlite3",
        session_id="session",
        workspace_dir=workspace,
    )
    session = Session.create("root", workspace)
    session.session_id = "session"
    return store, tool_runtime_for_session(
        session,
        workspace_dir=workspace,
        services=RuntimeServices(durable_store=store),
    )


def test_schedule_tools_cover_definition_lifecycle_and_history(tmp_path):
    store, runtime = _runtime(tmp_path)
    created = create_schedule_tool.call(
        {
            "action": "new",
            "name": "later",
            "prompt": "inspect later",
            "trigger": {"type": "once", "delay_seconds": 60},
        },
        runtime,
    )
    assert created.ok
    schedule_id = created.data["schedule_id"]
    assert "id" not in created.data
    assert list_schedules_tool.call({"schedule_id": schedule_id}, runtime).data["schedule_id"] == schedule_id
    assert list_schedules_tool.call({}, runtime).data["count"] == 1

    paused = update_schedule_tool.call({"schedule_id": schedule_id, "paused": True}, runtime)
    assert paused.ok and paused.data["status"] == "paused"
    resumed = update_schedule_tool.call({"schedule_id": schedule_id, "paused": False}, runtime)
    assert resumed.ok and resumed.data["status"] == "active"
    cancelled = cancel_schedule_tool.call(
        {"schedule_id": schedule_id, "reason": "changed mind"}, runtime
    )
    assert cancelled.ok and cancelled.data["status"] == "cancelled"
    assert list_schedules_tool.call({"schedule_id": schedule_id}, runtime).data["runs"] == []
    store.close()


def test_a_schedule_is_changed_in_place(tmp_path):
    store, runtime = _runtime(tmp_path)
    created = create_schedule_tool.call(
        {"action": "new", "name": "tests", "prompt": "run the tests", "trigger": {"type": "cron", "cron": "0 9 * * *"}, "max_retries": 2,
         "recovery_policy": "retry"},
        runtime,
    ).data

    def change(**values):
        return update_schedule_tool.call({"schedule_id": created["schedule_id"], **values}, runtime)

    changed = change(trigger={"type": "cron", "cron": "30 18 * * *"}, paused=True)
    assert changed.ok and changed.data["changed"] is True
    assert changed.data["trigger"]["cron"] == "30 18 * * *"
    assert changed.data["status"] == "paused"
    # What was left out stays.
    assert (changed.data["name"], changed.data["prompt"], changed.data["max_retries"]) == ("tests", "run the tests", 2)

    assert "Nothing to change" in change().err
    assert "every_seconds" in change(trigger={"type": "interval"}, paused=False).err
    assert list_schedules_tool.call({"schedule_id": created["schedule_id"]}, runtime).data["status"] == "paused"
    store.close()


def test_cancel_takes_a_schedule_or_a_run(tmp_path):
    store, runtime = _runtime(tmp_path)
    for arguments in ({}, {"schedule_id": "a", "run_id": "b"}):
        assert "schedule_id to end a schedule" in cancel_schedule_tool.call(arguments, runtime).err
    store.close()


def test_create_schedule_is_model_visible():
    assert create_schedule_tool.name == "create_schedule"
    assert create_schedule_tool.expose_to_model is True
    assert create_schedule_tool.defer_to_model is True


def test_create_schedule_reports_trigger_shape_error_cleanly(tmp_path):
    store, runtime = _runtime(tmp_path)
    result = create_schedule_tool.call(
        {
            "action": "new",
            "name": "broken",
            "prompt": "broken",
            "trigger": {"type": "interval"},
        },
        runtime,
    )
    assert not result.ok
    assert "every_seconds" in result.err
    store.close()


def _create(runtime, action, prompt="look", **trigger):
    trigger = trigger or {"type": "interval", "every_seconds": 60}
    return create_schedule_tool.call({"action": action, "prompt": prompt, "trigger": trigger}, runtime)


def test_the_answer_says_what_happens_when_it_is_due(tmp_path):
    store, runtime = _runtime(tmp_path)
    notes = {action: _create(runtime, action).data for action in ("notify", "here", "new")}
    assert {data["action"] for data in notes.values()} == set(notes)
    assert "on a phone that was paired" in notes["notify"]["note"]
    assert "goes on in this conversation" in notes["here"]["note"]
    assert "new conversation each time" in notes["new"]["note"]
    assert list_schedules_tool.call({}, runtime).data["count"] == 3
    store.close()


def test_the_same_one_is_not_added_twice(tmp_path):
    store, runtime = _runtime(tmp_path)
    first = _create(runtime, "here")
    again = _create(runtime, "here")
    assert again.data["schedule_id"] == first.data["schedule_id"]
    assert "Nothing was added" in again.data["note"]
    assert _create(runtime, "new").data["schedule_id"] != first.data["schedule_id"]
    store.close()


def test_a_time_that_has_passed_is_refused_with_the_time_it_is(tmp_path):
    store, runtime = _runtime(tmp_path)
    refused = _create(runtime, "notify", type="once", run_at="2020-01-01T09:00")
    assert not refused.ok and "already passed" in refused.err and "it is now" in refused.err
    assert list_schedules_tool.call({}, runtime).data["count"] == 0
    store.close()


def test_only_work_that_nobody_watches_needs_a_word(tmp_path):
    persistent, live = frozenset({"persistent_write"}), frozenset({"execution_control"})
    for tool, arguments, operations in (
        (create_schedule_tool, {"action": "notify"}, live),
        (create_schedule_tool, {"action": "here"}, live),
        (create_schedule_tool, {"action": "new"}, persistent),
        (create_schedule_tool, {}, persistent),
        (update_schedule_tool, {"schedule_id": "job"}, persistent),
        (update_schedule_tool, {"schedule_id": "job", "paused": False}, persistent),
        (update_schedule_tool, {"schedule_id": "job", "paused": True}, live),
        (update_schedule_tool, {"schedule_id": "job", "paused": True, "action": "new"}, persistent),
        (cancel_schedule_tool, {"schedule_id": "job"}, live),
    ):
        access = tool.describe_access(arguments)
        assert access.operations == operations, (tool.name, arguments)
        assert ("persistent_automation" in access.risk_flags) == (operations == persistent)
