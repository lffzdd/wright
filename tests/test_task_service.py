import os
import queue

import pytest

from tests.runtime_helpers import posix_only, tool_runtime_for_session
from wright.application.agent import build_agent_tools
from wright.application.agent.assembly import prepare_model_tools
from wright.application.execution.agent_operations import agent_completion_notice
from wright.application.tool_execution.agent_tools import (
    cancel_agent_tool,
    wait_agent_tool,
)
from wright.application.tool_execution.command_control import (
    shell_kill_tool,
    shell_output_tool,
)
from wright.domain.model.session import Session
from wright.infrastructure.tools.command import execute_command


def _session(tmp_path):
    session = Session.create("root", tmp_path)
    session.begin_user_turn("root")
    return session


def _agent_task(session, *, status="running"):
    record = session.control_plane.begin_task(
        root_turn_id=session.agent_root_turn_id,
        parent_id=None,
        tool_call_id="call_agent",
        depth=1,
        task="inspect the repository",
        requested_steps=5,
    )
    if status != "running":
        record = session.control_plane.finish_task(
            record.id,
            status=status,
            steps_used=2,
            result="agent result" if status == "completed" else "",
            error="agent error" if status == "failed" else "",
        )
    return record


def test_service_projects_agent_and_shell_without_copying_ownership(tmp_path):
    session = _session(tmp_path)
    agent_record = _agent_task(session, status="completed")
    runtime = tool_runtime_for_session(session, workspace_dir=tmp_path)
    launched = execute_command(
        "echo shell-result",
        run_in_background=True,
        runtime=runtime,
    )

    shell = runtime.capabilities.commands.wait(launched.data["command_id"], timeout=2)
    agent = runtime.capabilities.agents.get(agent_record.id)

    assert agent.status == "completed"
    assert agent.result == "agent result"
    assert agent.total_tokens == 0
    assert shell["status"] == "completed"
    assert shell["returncode"] == 0
    assert shell["output"].splitlines() == ["shell-result"]
    assert agent.id != launched.data["command_id"]


def test_agent_tools_query_and_wait(tmp_path):
    session = _session(tmp_path)
    record = _agent_task(session, status="completed")
    runtime = tool_runtime_for_session(session, workspace_dir=tmp_path)

    waited = wait_agent_tool.call({"agent_task_id": record.id, "timeout": 0}, runtime)

    assert waited.ok and waited.data["agent_task_id"] == record.id
    assert waited.data["status"] == "completed"
    assert "id" not in waited.data
    assert waited.data["wait_completed"] is True
    assert waited.data["usage"]["total_tokens"] == 0


def test_wait_timeout_observes_without_cancelling_shell_task(tmp_path):
    session = _session(tmp_path)
    runtime = tool_runtime_for_session(session, workspace_dir=tmp_path)
    launched = execute_command(
        "sleep 5 & wait",
        run_in_background=True,
        runtime=runtime,
    )
    command_id = launched.data["command_id"]

    observed = shell_output_tool.call(
        {"command_id": command_id, "timeout": 0}, runtime
    )

    assert observed.ok
    assert observed.data["status"] == "running"
    assert observed.data["wait_timed_out"] is True
    assert observed.data["cancel_requested"] is False
    cancelled = shell_kill_tool.call(
        {"command_id": command_id, "reason": "test cleanup"}, runtime
    )
    assert cancelled.ok
    assert cancelled.data["status"] == "cancelled"


def test_agent_cancel_and_command_terminate_keep_their_semantics(tmp_path):
    session = _session(tmp_path)
    agent_record = _agent_task(session)
    runtime = tool_runtime_for_session(session, workspace_dir=tmp_path)
    launched = execute_command(
        "sleep 5",
        run_in_background=True,
        runtime=runtime,
    )

    agent = cancel_agent_tool.call(
        {"agent_task_id": agent_record.id, "reason": "stop agent"}, runtime
    )
    shell = shell_kill_tool.call(
        {"command_id": launched.data["command_id"], "reason": "stop shell"}, runtime
    )

    assert agent.ok
    assert agent.data["status"] == "running"
    assert agent.data["cancel_requested"] is True
    assert shell.ok and shell.data["status"] == "cancelled"
    assert shell.data["command_id"] == launched.data["command_id"]
    assert runtime.capabilities.commands.get(launched.data["command_id"])["terminal"]


def test_agent_and_shell_completion_share_runtime_event_shape(tmp_path):
    session = _session(tmp_path)
    agent_record = _agent_task(session, status="completed")
    notifications = queue.Queue()
    runtime = tool_runtime_for_session(
        session,
        workspace_dir=tmp_path,
        notify_background_done=notifications.put,
    )
    launched = execute_command(
        "sleep 0.6; echo done",
        run_in_background=True,
        runtime=runtime,
    )
    shell_id = notifications.get(timeout=60)

    agent_event = agent_completion_notice(session.control_plane, agent_record.id)
    shell_event = runtime.capabilities.commands.notice(shell_id)

    assert shell_id == launched.data["command_id"]
    assert agent_event["type"] == shell_event["type"] == "task_notification"
    assert agent_event["task"]["agent_task_id"] == agent_record.id
    # A tool to read the rest with is named only when something is left out.
    assert "whole result" in agent_event["follow_up"]
    assert shell_event["task"]["command_id"] == shell_id
    assert shell_event["task"]["output"].splitlines() == ["done"] and "nothing more to read" in shell_event["follow_up"]
    numbers = "1..5000" if os.name == "nt" else "seq 5000"
    execute_command(f"sleep 0.6; {numbers}", run_in_background=True, runtime=runtime)
    long_event = runtime.capabilities.commands.notice(notifications.get(timeout=60))
    assert "shell_output" in long_event["follow_up"]
    # The end of a long output counts most, such as the summary of a test run.
    assert long_event["task"]["output"].split()[-2:] == ["4999", "5000"] and len(long_event["task"]["output"]) < 5_000
    # What a command wrote to a file is not in its output, and the model must not be told that it is.
    execute_command("sleep 0.6; echo done > build.log", run_in_background=True, runtime=runtime)
    silent_event = runtime.capabilities.commands.notice(notifications.get(timeout=60))
    assert silent_event["task"]["output"] == "" and "read that file" in silent_event["follow_up"]
    assert "id" not in agent_event["task"]
    assert "id" not in shell_event["task"]


def test_execution_controls_are_root_only_and_history_does_not_restore_retired_names(tmp_path):
    class UnusedLLM:
        context_limit = 128_000

    root_names = {
        tool.name
        for tool in build_agent_tools(
            UnusedLLM(), [], depth=0, max_depth=1, enable_scheduling=True
        )
    }
    child_names = {
        tool.name
        for tool in build_agent_tools(UnusedLLM(), [], depth=1, max_depth=1)
    }

    agent_controls = {"wait_agent", "cancel_agent"}
    command_controls = {
        "shell_output", "shell_kill",
    }
    autonomy = {
        "create_schedule", "update_schedule", "list_schedules", "cancel_schedule",
    }
    retired = {
        "get_task", "wait_task", "cancel_task", "list_tasks",
        "schedule_task", "list_task_runs", "get_agent", "get_agent_tree", "list_commands", "pause_schedule",
        "cancel_schedule_run",
    }
    assert agent_controls <= root_names
    assert command_controls <= root_names
    assert agent_controls.isdisjoint(child_names)
    assert command_controls.isdisjoint(child_names)
    assert autonomy <= root_names
    assert autonomy.isdisjoint(child_names)
    assert retired.isdisjoint(root_names)
    assert retired.isdisjoint(child_names)

    restored = Session.create("history", tmp_path)
    prepared = prepare_model_tools(
        restored,
        build_agent_tools(
            UnusedLLM(), [], depth=0, max_depth=1, enable_scheduling=True
        ),
    )
    schema_names = {item["name"] for item in prepared.schemas}
    registered = {tool.name for tool in prepared.tools}
    assert "schedule_task" not in registered
    assert "get_task" not in registered
    # Rarely used: no stub on every request; tool_search names it and call_tool runs it.
    assert "create_schedule" in registered
    assert "create_schedule" not in schema_names
    assert "call_tool" in schema_names
    search = next(item for item in prepared.schemas if item["name"] == "tool_search")
    assert "create_schedule" in search["description"]


@posix_only
def test_a_finished_foreground_command_with_long_output_is_not_announced_again(tmp_path):
    session = _session(tmp_path)
    notifications = queue.Queue()
    runtime = tool_runtime_for_session(
        session, workspace_dir=tmp_path, notify_background_done=notifications.put,
    )

    done = execute_command("seq 1 5000; exit 3", runtime=runtime)

    assert done.data["returncode"] == 3 and done.data["truncated"]
    # Its result was returned; the id is only there to read the other pages.
    more = shell_output_tool.call(
        {"command_id": done.data["command_id"], "offset": done.data["next_offset"]}, runtime
    )
    assert more.ok and more.data["terminal"]
    with pytest.raises(queue.Empty):
        notifications.get(timeout=0.3)
