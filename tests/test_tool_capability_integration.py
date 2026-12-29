import queue

from wright.application.composition.capabilities import assemble_tool_capabilities
from wright.application.execution.services import RuntimeServices
from wright.application.permission.workflow import AuthorizationWorkflow
from wright.application.scheduling.scheduler import JobScheduler
from wright.application.tool_execution.dispatch import ToolDispatchService
from wright.application.tool_execution.schedule import schedule_tools
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolCall
from wright.domain.policy import PermissionResponse
from wright.infrastructure.persistence.autonomy_store import AutonomyStore


def test_registered_management_tools_work_through_capability_restriction(tmp_path):
    store = AutonomyStore(tmp_path / "tasks.db", session_id="session", workspace_dir=tmp_path)
    events = queue.Queue()
    scheduler = JobScheduler(store, events)
    services = RuntimeServices(durable_store=store, job_scheduler=scheduler)
    session = Session.create("management", tmp_path, session_id="session")
    session.begin_user_turn("management")
    executor = ToolDispatchService(
        {t.name: t for t in schedule_tools},
        assemble_tool_capabilities(session, services, None, expose_scheduling=True),
        session=session,
        permission_workflow=AuthorizationWorkflow(
            approval_handler=lambda _: PermissionResponse("allow_once"),
        ),
    )

    def call(tool_name, **args):
        result = executor.execute([ToolCall(tool_name, args)])[0].result
        assert result.ok, f"{tool_name}: {result.err}"
        return result.data

    try:
        schedule = call(
            "create_schedule",
            action="new",
            name="once",
            prompt="work",
            trigger={"type": "once", "delay_seconds": 0},
        )
        schedule_id = schedule["schedule_id"]
        assert "id" not in schedule
        assert scheduler._wake.is_set()
        assert call("list_schedules", schedule_id=schedule_id)["schedule_id"] == schedule_id
        assert call("list_schedules")["count"] == 1
        assert call("update_schedule", schedule_id=schedule_id, paused=True)["status"] == "paused"
        assert call("update_schedule", schedule_id=schedule_id, paused=False)["status"] == "active"
        run_id = store.materialize_due()[0]
        listed = call("list_schedules", schedule_id=schedule_id)
        assert len(listed["runs"]) == 1
        assert listed["runs"][0]["run_id"] == run_id
        assert listed["runs"][0]["status"] == "queued"
        assert listed["runs"][0]["status"] != "pending"
        observed = call("list_schedules", run_id=run_id)
        assert observed["status"] == "queued"
        assert observed["outcome"] == "waiting"
        assert observed["terminal"] is False
        cancelled = call("cancel_schedule", run_id=run_id)
        assert cancelled["status"] == "cancelled"
        assert cancelled["schedule_status"] != "cancelled"
        assert call("cancel_schedule", schedule_id=schedule_id)["status"] == "cancelled"
    finally:
        scheduler.close()
        store.close()
