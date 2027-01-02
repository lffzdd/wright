"""Root-only tools for one delegated agent execution.

``agent_task_id`` identifies that delegation, also when it goes on after it
had ended. State stays on the Agent control plane.
"""

from __future__ import annotations

from typing import Any

from ...domain.model.agent.control import TERMINAL_AGENT_TASK_STATUSES, AgentTaskRecord
from ...domain.model.execution import (
    WAIT_ENDED_BY_MESSAGE,
    ExecutionKindMismatch,
    ExecutionNotFound,
    ExecutionWaitCancelled,
)
from ...domain.model.tool import ToolAccess, ToolResult
from ...domain.model.tool_definition import Tool
from ...domain.model.tool_runtime import ToolRuntime
from ..execution.agent_operations import how_to_go_on

_FILES_SHOWN = 50
NOT_MERGED = (
    "Its changes are only in its own worktree so far. Look at them there if you need to, "
    "and use merge_agent to bring them into your directory."
)


def agent_execution_view(record: AgentTaskRecord) -> dict[str, Any]:
    """Model view of one delegation. Fields come from the control-plane record."""
    terminal = record.status in TERMINAL_AGENT_TASK_STATUSES
    view: dict[str, Any] = {
        "agent_task_id": record.id,
        "status": record.status,
        "terminal": terminal,
        "parent_agent_task_id": record.parent_id,
        "children": list(record.children),
        "depth": record.depth,
        "description": record.task,
        **({"answers": record.last_message} if record.last_message else {}),
        "result": record.result,
        "error": record.error,
        "usage": {
            "prompt_tokens": record.prompt_tokens,
            "completion_tokens": record.completion_tokens,
            "total_tokens": record.total_tokens,
        },
        "steps_used": record.steps_used,
        "step_budget": record.step_budget,
        "cancel_requested": record.cancel_requested,
        "cancel_reason": record.cancel_reason,
    }
    if hint := how_to_go_on(record):
        view["go_on"] = hint
    if record.rounds > 1:
        view["round"] = record.rounds
    if record.user_messages:
        view["told_by_user"] = list(record.user_messages)
    if record.worktree:
        view["worktree"] = {"path": record.worktree, "branch": record.branch, "changed_files": record.changed_files[:_FILES_SHOWN]}
        if len(record.changed_files) > _FILES_SHOWN:
            view["worktree"]["changed_files_total"] = len(record.changed_files)
        if terminal:
            view["message"] = NOT_MERGED
    if record.cancel_requested and not terminal:
        view["message"] = (
            "Cancellation was requested. The delegation has not stopped yet."
        )
    return view


def agent_failure_display(record: AgentTaskRecord) -> dict[str, Any] | None:
    """``ToolResult.display`` of a common failure: interfaces explain its code, the model never sees it."""
    if not record.error_code:
        return None
    return {"error": {"code": record.error_code, "params": dict(record.error_params)}}


def _agents(runtime: ToolRuntime):
    agents = runtime.capabilities.agents if runtime.capabilities else None
    if agents is None:
        raise RuntimeError("agent tool requires agent operations")
    return agents


def _observe(exc: Exception, *, agent_task_id: str) -> ToolResult:
    if isinstance(exc, ExecutionKindMismatch):
        return ToolResult.fail(str(exc))
    if isinstance(exc, ExecutionNotFound):
        return ToolResult.fail(f"Unknown agent_task_id: {agent_task_id}")
    if isinstance(exc, ExecutionWaitCancelled):
        return ToolResult.fail(
            "This wait was cancelled. The agent delegation was not cancelled."
        )
    return ToolResult.fail(str(exc))


def wait_agent(arguments: dict[str, Any], runtime: ToolRuntime) -> ToolResult:
    agent_task_id = str(arguments["agent_task_id"])
    timeout = float(arguments.get("timeout", 30))
    try:
        record = _agents(runtime).wait(
            agent_task_id,
            timeout=timeout,
            cancellation_check=runtime.is_cancelled,
            message_waiting=runtime.user_message_waiting,
        )
    except (
        RuntimeError,
        ExecutionKindMismatch,
        ExecutionNotFound,
        ExecutionWaitCancelled,
        ValueError,
    ) as exc:
        return _observe(exc, agent_task_id=agent_task_id)
    data = agent_execution_view(record)
    data["wait_completed"] = data["terminal"]
    ended_early = not data["terminal"] and runtime.user_message_waiting()
    data["wait_timed_out"] = not data["terminal"] and not ended_early
    if ended_early:
        data["message"] = WAIT_ENDED_BY_MESSAGE
    return ToolResult.success(data, display=agent_failure_display(record))


def cancel_agent(arguments: dict[str, Any], runtime: ToolRuntime) -> ToolResult:
    agent_task_id = str(arguments["agent_task_id"])
    reason = str(arguments.get("reason") or "Root Agent requested cancellation")[:1_000]
    try:
        record, already = _agents(runtime).cancel(agent_task_id, reason)
    except (RuntimeError, ExecutionKindMismatch, ExecutionNotFound) as exc:
        return _observe(exc, agent_task_id=agent_task_id)
    data = agent_execution_view(record)
    data["already_terminal"] = already
    return ToolResult.success(data, display=agent_failure_display(record))


def _describe_read(arguments: dict[str, Any]) -> ToolAccess:
    return ToolAccess(
        frozenset({"internal_read"}),
        subject=str(arguments.get("agent_task_id") or ""),
        reason="observe a delegated agent execution",
    )


def _describe_cancel(arguments: dict[str, Any]) -> ToolAccess:
    return ToolAccess(
        frozenset({"execution_control"}),
        subject=str(arguments.get("agent_task_id") or ""),
        risk_flags=("controls_live_execution",),
        reason="request cooperative cancellation of a delegated agent execution",
    )


AGENT_ID = {"type": "string", "minLength": 1, "description": "Identifier of the agent, as spawn_agent returned it."}

wait_agent_tool = Tool(
    name="wait_agent",
    description=(
        "Wait up to timeout seconds for one subagent to end, and read its status, whole result, "
        "error and usage. timeout=0 reads them as they are now. A timeout sets wait_timed_out=true; "
        "the subagent goes on and has not failed."
    ),
    parameters={
        "type": "object",
        "properties": {
            "agent_task_id": AGENT_ID,
            "timeout": {
                "type": "number",
                "minimum": 0,
                "maximum": 300,
                "default": 30,
            },
        },
        "required": ["agent_task_id"],
        "additionalProperties": False,
    },
    call=wait_agent,
    defer_to_model=True,
    access_descriptor=_describe_read,
    required_capabilities=frozenset({"agents"}),
    is_concurrency_safe=lambda args: True,
    timeout_owner="tool",
)


cancel_agent_tool = Tool(
    name="cancel_agent",
    description=(
        "Request cooperative cancellation of one delegated agent execution and its "
        "descendants. The call reports the current status after the request. "
        "cancel_requested does not mean the delegation has already stopped. "
        "Cancelling an already terminal delegation does not change it."
    ),
    parameters={
        "type": "object",
        "properties": {
            "agent_task_id": AGENT_ID,
            "reason": {"type": "string", "maxLength": 1_000},
        },
        "required": ["agent_task_id"],
        "additionalProperties": False,
    },
    call=cancel_agent,
    access_descriptor=_describe_cancel,
    required_capabilities=frozenset({"agents"}),
    is_concurrency_safe=lambda args: False,
    defer_to_model=True,
)


agent_tools = [wait_agent_tool, cancel_agent_tool]
