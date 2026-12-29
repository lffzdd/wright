"""shell tool. Lifecycle belongs to CommandExecution."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any, TypeVar

from ....common.constants import MAX_TOOL_WAIT_SECONDS
from ....domain.model.command import CommandOutcome
from ....domain.model.tool import ToolResult
from ....domain.model.tool_definition import ALL_ROLES, Tool
from ....domain.model.tool_runtime import ToolRuntime
from ..file.shown import remember_shown_files
from .permissions import (
    describe_execute_command_access,
    is_execute_command_concurrency_safe,
)

logger = logging.getLogger(__name__)
_T = TypeVar("_T")
_FOREGROUND_SECONDS = 20
_ONLY_FOREGROUND_SECONDS = 120
# Other agents take milliseconds, and models write them here out of habit. Nobody waits this many seconds.
_SURELY_MILLISECONDS = 10_000
_CREATED_SHOWN = 10


def execute_command(
    command: str,
    cwd: str = "",
    timeout: float | None = None,
    run_in_background: bool = False,
    network: bool = False,
    ports: list[int] | None = None,
    outside_sandbox: bool = False,
    description: str = "",
    runtime: ToolRuntime | None = None,
) -> ToolResult:
    """执行 shell 命令。启动、输出、后台转换和清理由命令运行时负责。"""
    if not command.strip():
        return ToolResult.fail("command is empty; nothing was run")
    # The immutable grant alone controls isolation and networking.
    del network, ports, outside_sandbox
    capabilities = runtime.capabilities if runtime is not None else None
    commands = capabilities.commands if capabilities is not None else None
    if runtime is None or commands is None or capabilities is None:
        return ToolResult.fail("command tool requires command execution")
    if runtime.execution is None:
        return ToolResult.fail("command tool requires an invocation authorization")
    if timeout is None:
        # Without a background, running out of time ends the command.
        timeout = _FOREGROUND_SECONDS if runtime.allow_background_tasks else _ONLY_FOREGROUND_SECONDS
    elif timeout >= _SURELY_MILLISECONDS:
        timeout /= 1_000
    timeout = min(timeout, MAX_TOOL_WAIT_SECONDS)
    journal = getattr(runtime, "file_journal", None)
    before = _journaled(lambda: journal.capture()) if journal is not None else None
    outcome = commands.execute(
        command=command,
        description=description,
        timeout=timeout,
        run_in_background=run_in_background,
        elsewhere=bool(cwd),
        execution=runtime.execution,
        allow_background=runtime.allow_background_tasks,
        emit_output=runtime.emit_output,
        is_cancelled=runtime.is_cancelled,
        root_turn_id=capabilities.scope.root_turn_id,
        run_id=capabilities.scope.run_id,
        access_scope=runtime.access_scope,
        set_cwd=capabilities.set_cwd,
        message_waiting=runtime.user_message_waiting,
    )
    if outcome.ok and (shown := (outcome.data or {}).get("output")) and "returncode" in (outcome.data or {}):
        remember_shown_files(command, str(shown), runtime)
    created: list[str] = []
    if journal is not None and before is not None:
        data = outcome.data or {}
        if "returncode" in data and not data.get("left_running"):
            created = _journaled(lambda: journal.commit_capture(
                before, call_id=getattr(runtime, "tool_call_id", ""), tool_name="shell",
            )) or []
        elif data.get("command_id"):
            command_id = str(data["command_id"])
            _journaled(lambda: journal.hold(command_id, before, call_id=getattr(runtime, "tool_call_id", "")))
            commands.at_end(command_id, lambda: _journaled(lambda: journal.finish_held(command_id)))
    return _project(outcome, created)


def _journaled(record: Callable[[], _T]) -> _T | None:
    """The journal only serves undo; a damaged one or a full disk must not stop the command."""
    try:
        return record()
    except Exception as exc:
        logger.warning("change_journal_missed_a_command reason=%s", exc)
        return None


def _project(outcome: CommandOutcome, created: Sequence[str] = ()) -> ToolResult:
    result = ToolResult.success(outcome.data or {}) if outcome.ok else ToolResult.fail(
        outcome.error, data=outcome.data, code="error.command_stopped" if outcome.cancelled else "",
    )
    return replace(result, model_data=_for_model(outcome.data, created)) if outcome.data else result


def _for_model(data: dict[str, Any], created: Sequence[str] = ()) -> dict[str, Any]:
    """Without what the message says already, and without paging when the output is whole.

    ``created`` names new files that Git does not ignore: a tool may leave one, such as a lock file, that nobody asked for.
    """
    left_out = {"sandbox_denial"}
    if data.get("next_offset") is None and not data.get("truncated"):
        left_out |= {"offset", "next_offset", "truncated", "storage_truncated"}
    shown = {key: value for key, value in data.items() if key not in left_out}
    if created:
        more = len(created) - _CREATED_SHOWN
        shown["created_files"] = [*created[:_CREATED_SHOWN], *([f"and {more} more"] if more > 0 else [])]
    return shown


_IN_BACKGROUND = (
    "A command still running after its timeout goes on in the background, and so does what it leaves running with &. "
    "You are told when it ends, with its output: do not poll it, go on with other work or end your turn."
)
_IN_FOREGROUND = (
    "A command that runs past its timeout is stopped, and so is what it leaves running with &. "
    "Of a large output you get the beginning and the end."
)

execute_command_tool = Tool(
    name="shell",
    roles=ALL_ROLES,
    approval_details=lambda args, cwd: {
        "command": str(args.get("command", "")), "command_note": str(args.get("description") or ""),
    },
    description=(
        "Run a shell command. It runs in a sandbox: it can write only to the workspace and $TMPDIR, where temporary files go, "
        "and reaches package registries; the user is asked about other sites. "
        "The working directory stays from one call to the next. " + _IN_BACKGROUND
    ),
    parameters={
        "type": "object",
        "properties": {
            "command": {"type": "string", "minLength": 1},
            "cwd": {
                "type": "string",
                "description": "Folder to run this command in, from the project folder. Left out: where the last cd led, shown as cwd in results",
            },
            "description": {
                "type": "string",
                "description": "What it does, in a few words of the user's language. Only for scripts and long commands",
            },
            "network": {
                "type": "boolean", "default": False,
                "description": "Ask the user once for every site, for a command in the background. On Windows, for any network access",
            },
            "outside_sandbox": {
                "type": "boolean",
                "default": False,
                "description": (
                    "Ask the user to let it run outside the sandbox. From the start for what needs their sign-ins, keychain, "
                    "services, devices or other apps (gh, docker, cloud and cluster CLIs), or after the sandbox stopped it. "
                    "Only for that command, and never after the user or a rule refused"
                ),
            },
            "ports": {
                "type": "array",
                "items": {"type": "integer"},
                "description": (
                    "For a server that others should reach: the ports it listens on, on localhost, all in one command if "
                    "several servers talk to each other. It runs in the background and the call returns once it answers. "
                    "Make it use exactly these (vite --port 5173 --strictPort). Not for tests that start their own. Not on Windows"
                ),
            },
            "timeout": {
                "type": "integer",
                "description": (
                    f"Seconds to wait, up to {MAX_TOOL_WAIT_SECONDS} (default {_FOREGROUND_SECONDS}). "
                    "Set it for builds and tests whose result you need next"
                ),
            },
            "run_in_background": {"type": "boolean", "default": False, "description": "Do not wait at all"},
        },
        "required": ["command"],
    },
    call=lambda args, runtime: execute_command(**args, runtime=runtime),
    access_descriptor=describe_execute_command_access,
    is_concurrency_safe=is_execute_command_concurrency_safe,
    required_capabilities=frozenset({"execution", "cwd", "commands"}),
    timeout_owner="tool",
    cwd_argument="cwd",
)


def foreground_shell_tool(tool: Tool) -> Tool:
    """The shell for an agent without background commands: it neither offers nor describes them."""
    properties = {
        name: schema for name, schema in tool.parameters["properties"].items() if name not in {"ports", "run_in_background"}
    }
    properties["timeout"] = {
        "type": "integer",
        "description": (
            f"Seconds after which it is stopped, up to {MAX_TOOL_WAIT_SECONDS} (default: {_ONLY_FOREGROUND_SECONDS}). "
            "Set it for builds and test suites that take longer"
        ),
    }
    return replace(
        tool, description=tool.description.replace(_IN_BACKGROUND, _IN_FOREGROUND),
        parameters={**tool.parameters, "properties": properties},
    )


__all__ = ["execute_command", "execute_command_tool", "foreground_shell_tool"]
