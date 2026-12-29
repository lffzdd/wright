"""Query and control tools for shell commands owned by this session."""

from __future__ import annotations

from ...common.constants import MAX_TOOL_WAIT_SECONDS
from ...domain.model.execution import (
    ExecutionKindMismatch,
    ExecutionNotFound,
    ExecutionWaitCancelled,
)
from ...domain.model.tool import ToolAccess, ToolResult
from ...domain.model.tool_definition import Tool
from ...domain.model.tool_runtime import ToolCancelledError, ToolRuntime


def _commands(runtime: ToolRuntime | None):
    if runtime is None or runtime.capabilities is None or runtime.capabilities.commands is None:
        raise RuntimeError("command control requires command execution")
    return runtime.capabilities.commands


def shell_output(
    command_id: str,
    offset: int | None = None,
    limit: int | None = None,
    timeout: float | None = None,
    pattern: str = "",
    runtime: ToolRuntime | None = None,
) -> ToolResult:
    """Read the output, one page from an offset, or the lines that match a pattern; with timeout, first wait up to that long for the end."""
    try:
        commands = _commands(runtime)
        if timeout is not None:
            view = commands.wait(
                command_id,
                timeout=min(timeout, MAX_TOOL_WAIT_SECONDS),
                offset=offset,
                limit=limit,
                pattern=pattern,
                cancellation_check=runtime.is_cancelled if runtime else None,
                message_waiting=runtime.user_message_waiting if runtime else None,
            )
        else:
            view = commands.get(command_id, offset=offset, limit=limit, pattern=pattern)
    except ExecutionWaitCancelled as exc:
        raise ToolCancelledError(str(exc)) from exc
    except (ExecutionNotFound, ExecutionKindMismatch, TypeError, ValueError) as exc:
        return ToolResult.fail(str(exc))
    return ToolResult.success(view)


def shell_kill(
    command_id: str,
    reason: str = "terminated by tool",
    runtime: ToolRuntime | None = None,
) -> ToolResult:
    try:
        view = _commands(runtime).terminate(command_id, reason)
    except (ExecutionNotFound, ExecutionKindMismatch) as exc:
        return ToolResult.fail(str(exc))
    return ToolResult.success(view)


def list_commands(
    scope: str = "current_user_turn",
    status: str | None = None,
    limit: int = 100,
    cursor: str | None = None,
    runtime: ToolRuntime | None = None,
) -> ToolResult:
    try:
        page = _commands(runtime).list(
            scope=scope, status=status, limit=limit, cursor=cursor
        )
    except (TypeError, ValueError) as exc:
        return ToolResult.fail(str(exc))
    return ToolResult.success(page)


shell_output_tool = Tool(
    name="shell_output",
    description=(
        "Read a background shell command's output and its status. "
        "Set timeout (seconds) to wait for it to end first; a timeout does not "
        "terminate it. Of a large output you get the beginning and the end; "
        "set pattern to find lines in all of it, such as error|failed. Each comes with its offset; "
        "set offset to read one page from there, and continue with offset=next_offset."
    ),
    parameters={
        "type": "object",
        "properties": {
            "command_id": {"type": "string"},
            "pattern": {"type": "string", "description": "Regular expression, ignoring case; only lines that match it"},
            "offset": {"type": "integer", "minimum": 0, "description": "Byte to read from; omit for the beginning and the end"},
            "limit": {"type": "integer", "minimum": 1, "description": "Bytes to return; omit for the usual size"},
            "timeout": {"type": "number", "minimum": 0, "description": f"Seconds to wait for the command to end before reading, up to {MAX_TOOL_WAIT_SECONDS}; omit to read now"},
        },
        "required": ["command_id"],
    },
    call=lambda args, runtime: shell_output(**args, runtime=runtime),
    # The result of a command that goes on, or that was cut, names it.
    defer_to_model=True,
    required_capabilities=frozenset({"commands"}),
    access_descriptor=lambda _: ToolAccess.internal_read(),
    timeout_owner="tool",
)

shell_kill_tool = Tool(
    name="shell_kill",
    description="Terminate a shell command and the process group this execution owns.",
    parameters={
        "type": "object",
        "properties": {"command_id": {"type": "string"}},
        "required": ["command_id"],
    },
    call=lambda args, runtime: shell_kill(**args, runtime=runtime),
    defer_to_model=True,
    required_capabilities=frozenset({"commands"}),
    access_descriptor=lambda _: ToolAccess(frozenset({"execution_control"})),
)

list_commands_tool = Tool(
    name="list_commands",
    description=(
        "List shell commands for this session. scope=current_user_turn is the default; "
        "scope=session includes earlier turns. Use cursor to continue past the page."
    ),
    parameters={
        "type": "object",
        "properties": {
            "scope": {
                "type": "string",
                "enum": ["current_user_turn", "session"],
                "default": "current_user_turn",
            },
            "status": {"type": "string"},
            "limit": {"type": "integer", "default": 100, "minimum": 1, "maximum": 100},
            "cursor": {"type": "string"},
        },
    },
    call=lambda args, runtime: list_commands(**args, runtime=runtime),
    required_capabilities=frozenset({"commands"}),
    access_descriptor=lambda _: ToolAccess.internal_read(),
    defer_to_model=True,
)

command_tools = [
    shell_output_tool,
    shell_kill_tool,
    list_commands_tool,
]

__all__ = [
    "command_tools",
    "list_commands",
    "list_commands_tool",
    "shell_kill",
    "shell_kill_tool",
    "shell_output",
    "shell_output_tool",
]
