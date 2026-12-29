"""Bring what a subagent changed in its own directory into the one of the main conversation."""

from __future__ import annotations

from typing import Any

from ...domain.gateway.agent_worktrees import MergeOutcome
from ...domain.gateway.tool_capabilities import DelegationOperations
from ...domain.model.agent.control import (
    TERMINAL_AGENT_TASK_STATUSES,
    AgentControlError,
    AgentTaskRecord,
)
from ...domain.model.tool import ToolAccess, ToolResult
from ...domain.model.tool_definition import Tool
from ...domain.model.tool_names import MERGE_AGENT
from ...domain.model.tool_runtime import ToolRuntime
from ...domain.model.workspace.worktree import WorktreeError
from ..tool_execution.agent_tools import AGENT_ID
from ..workspace.change_lock import ChangeBusyError, workspace_change_lock
from .child_run import emit_task, worktree_of

_CONFLICTS = {
    "both_changed": "changed here and by the agent",
    "deleted_here": "deleted here, changed by the agent",
    "deleted_there": "changed here, deleted by the agent",
}


def merge_child(
    delegation: DelegationOperations, record: AgentTaskRecord, journal: Any, *, call_id: str, mark_conflicts: bool,
) -> MergeOutcome:
    """Merge, record it as changes of this session, and give the worktree back once nothing more is in it.

    Raises WorktreeError or ChangeBusyError with nothing changed.
    """
    workspace, project_root, _ = delegation.place()
    context = worktree_of(record, project_root)
    if context is None or not context.execution_root.is_dir():
        raise WorktreeError("the directory of this agent is gone")
    with workspace_change_lock(workspace):
        before = journal.capture() if journal is not None else None
        outcome = delegation.worktrees.merge(context, workspace, mark_conflicts=mark_conflicts)
        if journal is not None and outcome.merged:
            journal.commit_capture(before, call_id=call_id, tool_name=MERGE_AGENT)
    if outcome.applied:
        # The agent's version of a file in conflict stays on its branch.
        delegation.worktrees.remove(context, keep_work=bool(outcome.conflicts))
        delegation.set_worktree(record.id)
    return outcome


def _call(arguments: dict[str, Any], runtime: ToolRuntime) -> ToolResult:
    delegation = runtime.capabilities.delegation if runtime.capabilities is not None else None
    if delegation is None or delegation.get is None:
        return ToolResult.fail("merge_agent requires delegation capability")
    try:
        record = delegation.get(str(arguments["agent_task_id"]))
        if record.status not in TERMINAL_AGENT_TASK_STATUSES:
            return ToolResult.fail("The agent is still working. Wait until it has ended.")
        if not record.worktree:
            return ToolResult.success({
                "agent_task_id": record.id, "merged_files": [], "conflicts": [],
                "message": (
                    "There is nothing to merge: its changes were merged already, or it changed nothing."
                    if record.isolated else "This agent worked in your directory, so its changes are there already."
                ),
            })
        outcome = merge_child(
            delegation, record, runtime.file_journal, call_id=runtime.tool_call_id, mark_conflicts=True,
        )
    except (AgentControlError, WorktreeError, ChangeBusyError) as exc:
        return ToolResult.fail(str(exc))
    emit_task(runtime, delegation.get(record.id))
    return ToolResult.success(merge_view(record, outcome))


def merge_view(record: AgentTaskRecord, outcome: MergeOutcome) -> dict[str, Any]:
    view: dict[str, Any] = {
        "agent_task_id": record.id,
        "merged_files": list(outcome.merged),
        "conflicts": [
            {"file": item.path, "what": _CONFLICTS[item.kind], "conflict_markers": item.marked} for item in outcome.conflicts
        ],
    }
    said = []
    if any(item.marked for item in outcome.conflicts):
        said.append(
            "Files with conflict_markers hold both versions between <<<<<<< and >>>>>>>: resolve each of them now, "
            "keeping what both sides meant to do."
        )
    if any(not item.marked for item in outcome.conflicts):
        said.append(
            "The other files in conflict were left as they are here. The agent's version: "
            f"git show {record.branch}:<file>. Decide which one is right."
        )
    if outcome.conflicts:
        said.append("Tell the user which files were in conflict and how you resolved them.")
    if said:
        view["message"] = " ".join(said)
    return view


merge_agent_tool = Tool(
    name=MERGE_AGENT,
    description=(
        "Bring the changes of a subagent that worked with isolation=\"worktree\" into your directory, once it has ended. "
        "Files that only it changed are taken over, files you both changed are merged. Where that is not possible you get "
        "the list of conflicts, with both versions marked in the file. Merge one agent after the other. "
        "Nothing is committed."
    ),
    parameters={
        "type": "object",
        "properties": {"agent_task_id": AGENT_ID},
        "required": ["agent_task_id"],
        "additionalProperties": False,
    },
    call=_call,
    defer_to_model=True,
    access_descriptor=lambda args: ToolAccess(
        frozenset({"execution_control"}),
        subject=str(args.get("agent_task_id") or ""),
        risk_flags=("controls_live_execution",),
        reason="bring the changes of a delegated agent into the workspace",
    ),
    is_concurrency_safe=lambda args: False,
    required_capabilities=frozenset({"delegation"}),
)

__all__ = ["merge_agent_tool", "merge_child", "merge_view"]
