"""How long a tool may wait, and what ends the wait early."""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest

from tests.runtime_helpers import tool_runtime_for_session
from wright.application.command import execution as command_execution
from wright.application.composition.capabilities import assemble_tool_capabilities
from wright.application.execution.agent_operations import AgentExecution
from wright.application.tool_execution.command_control import shell_kill, shell_output
from wright.application.tool_execution.dispatch import ToolDispatchService
from wright.common.constants import MAX_TOOL_WAIT_SECONDS
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolCall, ToolResult
from wright.domain.model.tool_definition import Tool
from wright.domain.policy import ToolAccess
from wright.infrastructure.tools.command import execute_command

SLEEP = "sleep 30"  # PowerShell knows it too


@pytest.fixture
def session(tmp_path):
    return Session.create("waits", tmp_path)


@pytest.mark.parametrize("owner", ["tool", "executor"])
def test_a_tools_own_timeout_argument_is_passed_on_unchanged(tmp_path, owner):
    # An MCP server may count in milliseconds; 60000 must not become 30.
    seen = []
    tool = Tool(
        "mcp__runner__test", "", {"type": "object", "properties": {"timeout": {"type": "integer"}}},
        lambda args, runtime: seen.append(args["timeout"]) or ToolResult.success("ok"),
        access_descriptor=lambda args: ToolAccess.internal_read(reason="test"), timeout_owner=owner,
    )
    dispatcher = ToolDispatchService(
        {tool.name: tool}, assemble_tool_capabilities(None, None, None, workspace_dir=tmp_path), tool_timeout=5,
    )
    assert dispatcher.execute([ToolCall(tool.name, {"timeout": 60_000}, "c")])[0].result.ok
    assert seen == [60_000]


@pytest.mark.parametrize(("background", "asked", "waits"), [
    (True, None, 20), (True, 300, 300), (True, 9_000, MAX_TOOL_WAIT_SECONDS), (True, 120_000, 120),
    (False, None, 120), (False, 300, 300), (False, 5, 5),
])
def test_the_shell_waits_as_long_as_asked_up_to_the_limit(session, background, asked, waits):
    runtime = tool_runtime_for_session(session, allow_background_tasks=background)
    seen = {}
    commands = replace(
        runtime.capabilities.commands,
        execute=lambda **options: seen.update(options) or command_execution.CommandOutcome(True),
    )
    runtime.capabilities = replace(runtime.capabilities, commands=commands)
    execute_command("make", timeout=asked, runtime=runtime)
    assert seen["timeout"] == waits


def test_a_stopped_command_says_how_to_get_more_time(session):
    runtime = tool_runtime_for_session(session, allow_background_tasks=False)
    result = execute_command(SLEEP, timeout=0.3, runtime=runtime)
    assert not result.ok
    assert "larger timeout (up to 600)" in result.err


def test_a_message_moves_a_long_command_to_the_background(session, monkeypatch):
    monkeypatch.setattr(command_execution, "_MESSAGE_GRACE_SECONDS", 0.4)
    runtime = tool_runtime_for_session(session)
    runtime.message_check = lambda: True
    started = time.monotonic()
    result = execute_command(SLEEP, timeout=25, runtime=runtime)
    try:
        assert 0.4 <= time.monotonic() - started < 15
        assert result.ok and result.data["timed_out"] is False
        assert "The user sent a message" in result.data["message"]
        assert not shell_output(result.data["command_id"], runtime=runtime).data["terminal"]
    finally:
        shell_kill(result.data["command_id"], runtime=runtime)


def test_a_command_about_to_end_is_not_moved(session):
    runtime = tool_runtime_for_session(session)
    runtime.message_check = lambda: True
    result = execute_command("echo done", timeout=25, runtime=runtime)
    assert result.data["returncode"] == 0 and "command_id" not in result.data


def test_a_message_never_stops_a_command_that_has_no_background(session, monkeypatch):
    monkeypatch.setattr(command_execution, "_MESSAGE_GRACE_SECONDS", 0.0)
    runtime = tool_runtime_for_session(session, allow_background_tasks=False)
    runtime.message_check = lambda: True
    result = execute_command("echo done", timeout=25, runtime=runtime)
    assert result.ok and result.data["returncode"] == 0


def test_a_message_ends_the_wait_for_a_command_but_not_the_command(session):
    runtime = tool_runtime_for_session(session)
    command = execute_command(SLEEP, run_in_background=True, runtime=runtime).data["command_id"]
    arrived = threading.Event()
    runtime.message_check = arrived.is_set
    threading.Timer(0.3, arrived.set).start()
    try:
        started = time.monotonic()
        view = shell_output(command, timeout=25, runtime=runtime).data
        assert time.monotonic() - started < 15
        assert not view["terminal"] and not view["wait_timed_out"]
        assert view["message"].startswith("The user sent a message")
    finally:
        shell_kill(command, runtime=runtime)


def test_a_message_ends_the_wait_for_an_agent():
    record = SimpleNamespace(status="running")
    operations = AgentExecution.__new__(AgentExecution)
    operations._identity = SimpleNamespace(require=lambda *_: None)
    operations._load = lambda _id: record
    started = time.monotonic()
    assert operations.wait("a", timeout=25, message_waiting=lambda: True) is record
    assert time.monotonic() - started < 5
