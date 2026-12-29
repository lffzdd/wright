"""Sub-Agent execution adapter backed by the shared Agent control plane."""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from ...core.logger import get_logger
from ...domain.gateway.agent_definitions import IAgentDefinitions
from ...domain.gateway.llm_gateway import ILLMProvider
from ...domain.gateway.request_log import RequestLog
from ...domain.model.agent import CapabilityError
from ...domain.model.agent.control import (
    TERMINAL_AGENT_TASK_STATUSES,
    AgentControlError,
)
from ...domain.model.agent.definition import AgentDefinition
from ...domain.model.session import DelegatedTranscript
from ...domain.model.tool import ToolAccess, ToolResult
from ...domain.model.tool_definition import Tool
from ...domain.model.tool_names import MESSAGE_AGENT, SPAWN_AGENT
from ...domain.model.tool_runtime import ToolRuntime
from ..execution.roles import tools_for_role
from ..models.selection import client_for_model
from ..permission.workflow import AuthorizationWorkflow
from ..session_runtime.publisher import EventPublisher
from ..tool_execution.agent_tools import (
    AGENT_ID,
    agent_execution_view,
    agent_tools,
    public_agent_tree,
)
from ..tool_execution.command_control import command_tools
from ..tool_execution.schedule import schedule_tools
from .child_merge import merge_agent_tool
from .child_run import ChildRun, ChildRunner, Place, emit_task

# Stops a child that loops; ordinary work ends on its own. The turn's shared token
# budget, the deadline below and the user's Stop are the working limits.
DEFAULT_CHILD_MAX_STEPS = 200
# Interactive default: root spawns leaves only. Nested spawn stays available
# when a caller passes a higher max_depth (durable runs use 2).
DEFAULT_MAX_DEPTH = 1
# Includes time the child spends waiting for the user to approve something.
DEFAULT_CHILD_TIMEOUT = 1_800.0


SPAWN_AGENT_PARAMETERS = {
    "type": "object",
    "properties": {
        "title": {
            "type": "string",
            "maxLength": 80,
            "description": "A few words naming the subtask for the user, e.g. \"Map the web routes\".",
        },
        "task": {
            "type": "string",
            "minLength": 1,
            "maxLength": 4_000,
            "description": (
                "A self-contained subtask. The child Agent cannot see parent "
                "history, so include full background, goal, constraints, and "
                "expected output."
            ),
        },
        "run_in_background": {
            "type": "boolean",
            "default": False,
            "description": (
                "If true, launch the isolated agent and return its agent_task_id immediately."
            ),
        },
        "isolation": {
            "type": "string",
            "enum": ["worktree"],
            "description": (
                "Give it a copy of the project as it is now to work in, a Git worktree. Use it when several subagents "
                "change files at the same time. What it changed comes to you with merge_agent."
            ),
        },
    },
    "required": ["task"],
    "additionalProperties": False,
}

SPAWN_AGENT_DESCRIPTION = (
    "Hand a self-contained subtask to a child subagent with an isolated context. "
    "Calls sent in one reply run at the same time. A call sent in a later reply only "
    "starts once the earlier ones have finished, so send the calls for independent "
    "subtasks together. "
    "The child shares the workspace and permission boundary, but not your "
    "history, long-term memory, or ask_user: put everything it needs in the task. "
    "Use get_agent, wait_agent, or cancel_agent with its agent_task_id, and message_agent to have it go on, "
    "also after it has ended. "
    "run_in_background=true is root-only; you are told when it ends, with its result, both while you work and after your reply."
)


# Room for the descriptions of user-defined subagents on every request.
_CATALOG_CHARS = 2_500
_MIN_DESCRIPTION_CHARS = 20


def _tools_of(definition: AgentDefinition | None, tools: Sequence[Tool]) -> list[Tool]:
    """The tools a subagent gets, never more than its definition names."""
    if definition is not None and definition.offered is not None:
        tools = definition.offered
    if definition is None or definition.tools is None:
        return tools_for_role(tools, "child")
    only = set(definition.tools)
    if definition.tools_optional:
        # None left would be a subagent that cannot do its work; then the reason below is better.
        only = only & {tool.name for tool in tools_for_role(tools, "child")} or only
    return tools_for_role(tools, "child", only)


def _definition_catalog(
    definitions: IAgentDefinitions | None, child_tools: Sequence[Tool],
) -> str:
    """The subagents spawn_agent can start by name; "" when none are defined.

    Read when the tool is built, so the tool list stays the same for the whole
    session, unless it goes on as another work. Broken ones are named too: asked for one, the model gets the
    reason instead of quietly starting an ordinary subagent.
    """
    usable: list[tuple[str, str]] = []
    broken: list[str] = []
    for entry in definitions.entries() if definitions is not None else ():
        try:
            if entry.definition is None:
                raise CapabilityError(entry.error)
            _tools_of(entry.definition, child_tools)
        except CapabilityError as exc:
            logger.warning("subagent %s cannot be used: %s", entry.path, exc)
            broken.append(entry.name)
            continue
        usable.append((entry.name, entry.definition.description))
    if not usable and not broken:
        return ""
    room = _CATALOG_CHARS // max(1, len(usable))
    lines = [
        (
            " Set agent to give the subtask to one of the subagents defined by the user or the project, "
            "when its description fits or the user names it; leave agent out for a general subagent."
        ),
        "<subagents>",
    ]
    for name, description in usable:
        limit = max(_MIN_DESCRIPTION_CHARS, room - len(name))
        lines.append(f"- {name}: {description if len(description) <= limit else description[: limit - 1] + '…'}")
    if broken:
        lines.append(f"Defined but not usable (asking for one returns the reason): {', '.join(broken)}")
    lines.append("</subagents>")
    return "\n".join(lines)


def with_agents(tool: Tool, definitions: IAgentDefinitions | None, child_tools: Sequence[Tool]) -> Tool:
    """``spawn_agent``, naming the subagents there are."""
    catalog = _definition_catalog(definitions, child_tools)
    return replace(
        tool, description=SPAWN_AGENT_DESCRIPTION + catalog,
        parameters=SPAWN_AGENT_PARAMETERS if not catalog else {
            **SPAWN_AGENT_PARAMETERS,
            "properties": {"agent": _AGENT_PARAMETER, **SPAWN_AGENT_PARAMETERS["properties"]},
        },
    )


_AGENT_PARAMETER = {
    "type": "string",
    "description": "Name of a defined subagent. Leave out for a general subagent.",
}


logger = get_logger(__name__)

_RESUME_WAIT = 15.0


class _Children:
    """The tools with which one agent starts subagents and tells them to go on."""

    def __init__(
        self,
        llm: ILLMProvider,
        base_tools: Sequence[Tool],
        *,
        depth: int,
        max_depth: int,
        child_max_steps: int,
        child_timeout: float,
        runner: ChildRunner,
        definitions: IAgentDefinitions | None,
    ) -> None:
        if depth < 0 or max_depth < 1 or depth >= max_depth:
            raise ValueError("spawn_agent requires 0 <= depth < max_depth")
        if child_max_steps < 1:
            raise ValueError("child_max_steps must be > 0")
        if child_timeout <= 0:
            raise ValueError("child_timeout must be > 0")
        self._llm = llm
        self._base_tools = base_tools
        self._depth = depth
        self._max_depth = max_depth
        self._child_max_steps = child_max_steps
        self._child_timeout = child_timeout
        self._runner = runner
        self._definitions = definitions

    def _kind(self, name: str) -> tuple[AgentDefinition | None, ILLMProvider, list[Tool]]:
        """The definition of a subagent with its model and tools. ValueError when it cannot be honoured in full."""
        definition: AgentDefinition | None = None
        llm = self._llm
        if name:
            if self._definitions is None:
                raise ValueError("no subagents are defined here")
            definition = self._definitions.get(name)
            if definition.model:
                llm = client_for_model(llm, definition.model)
        return definition, llm, _tools_of(definition, self._base_tools)

    def _with_agent_tools(self, tools: list[Tool], depth: int, max_depth: int) -> list[Tool]:
        return build_agent_tools(
            self._llm,
            tools,
            depth=depth,
            max_depth=max_depth,
            child_max_steps=self._child_max_steps,
            child_timeout=self._child_timeout,
            render_subagents=self._runner.render,
            permission_workflow=self._runner.permission_workflow,
            publisher=self._runner.publisher,
            permission_service=self._runner.permission_service,
            request_log=self._runner.request_log,
        )

    def spawn(self, arguments: dict[str, Any], runtime: ToolRuntime) -> ToolResult:
        task = arguments["task"].strip()
        run_in_background = bool(arguments.get("run_in_background", False))
        isolated = arguments.get("isolation") == "worktree"
        capabilities = runtime.capabilities
        delegation = capabilities.delegation if capabilities is not None else None
        execution = runtime.execution
        if capabilities is None or execution is None or delegation is None:
            return ToolResult.fail("spawn_agent requires delegation capability")
        if run_in_background and capabilities.scope.agent_task_id is not None:
            return ToolResult.fail("Child Agents cannot launch background Agents")
        if isolated and delegation.worktrees is None:
            return ToolResult.fail(
                "A subagent can only get a directory of its own in a Git project. Leave isolation out, "
                "and do not let two subagents change the same files at once."
            )
        # Checked before the task exists: a definition that cannot be honoured in
        # full starts nothing, rather than a subagent with more tools than it allows.
        name = str(arguments.get("agent") or "").strip()
        try:
            definition, llm, tools = self._kind(name)
        except ValueError as exc:
            return ToolResult.fail(
                f"Subagent {name!r} was not started: {exc}. Tell the user; do not give this "
                "task to a general subagent instead unless they agree, because it may have more tools."
            )
        depth = self._depth + 1
        max_depth = min(self._max_depth, delegation.limits()["max_depth"])
        root_turn_id = capabilities.scope.root_turn_id
        if not root_turn_id:
            return ToolResult.fail("spawn_agent requires an active run scope")
        access_scope = runtime.access_scope
        if access_scope is None:
            return ToolResult.fail("spawn_agent requires an execution access scope")
        if execution.environment_id != "local":
            return ToolResult.fail(
                f"spawn_agent does not support execution environment {execution.environment_id}"
            )
        try:
            parent_cwd = execution.cwd()
        except Exception as exc:
            return ToolResult.fail(
                f"spawn_agent could not read the parent cwd: {type(exc).__name__}: {exc}"
            )
        if parent_cwd.environment_id != "local":
            return ToolResult.fail(
                f"spawn_agent does not support cwd environment {parent_cwd.environment_id}"
            )
        try:
            record = delegation.begin_task(
                root_turn_id=root_turn_id,
                parent_id=capabilities.scope.agent_task_id,
                tool_call_id=runtime.tool_call_id,
                depth=depth,
                task=task,
                title=str(arguments.get("title") or ""),
                requested_steps=self._child_max_steps,
                max_depth=max_depth,
                agent=name,
                model=str(getattr(llm, "model", "") or ""),
                isolated=isolated,
            )
        except AgentControlError as exc:
            return ToolResult.fail(
                f"AgentControlError: {exc}",
                data={"status": "rejected", "reason": str(exc)},
            )
        emit_task(runtime, record)
        if record.status != "running":
            return ToolResult.fail(record.error, data=agent_execution_view(record))

        # A user-defined subagent does its own work: it cannot start others.
        can_delegate = definition is None and depth < max_depth
        workspace = Path(access_scope.origin)
        return ChildRun(
            self._runner, record, delegation, runtime,
            prompt=task,
            llm=llm,
            tools=self._with_agent_tools(tools, depth, max_depth) if can_delegate else tools,
            place=Place(workspace, access_scope.project_root or workspace, Path(parent_cwd.value)),
            definition=definition,
            can_delegate=can_delegate,
        ).start(background=run_in_background)

    def message(
        self, arguments: dict[str, Any], runtime: ToolRuntime, *, by_user: bool = False, coordinator: Any = None,
    ) -> ToolResult:
        """Tell a subagent more. A running one reads it between two steps, one that ended goes on from where it was."""
        task_id, text = str(arguments["agent_task_id"]), str(arguments["message"]).strip()
        capabilities = runtime.capabilities
        delegation = capabilities.delegation if capabilities is not None else None
        if delegation is None or delegation.reopen_task is None:
            return ToolResult.fail("message_agent requires delegation capability")
        deadline = time.monotonic() + _RESUME_WAIT
        while True:
            try:
                record = delegation.get(task_id)
                if record.parent_id is not None:
                    return ToolResult.fail("Only an agent that you started yourself can be told more")
                if delegation.send_message(task_id, text, by_user=by_user):
                    view = agent_execution_view(delegation.get(task_id))
                    view["message"] = "It is running and reads this after its current step."
                    return ToolResult.success(view)
                if record.status in TERMINAL_AGENT_TASK_STATUSES:
                    return self._go_on(record, text, delegation, runtime, by_user=by_user, coordinator=coordinator)
            except AgentControlError as exc:
                return ToolResult.fail(str(exc))
            # It has given its answer and is about to be marked as ended.
            if time.monotonic() >= deadline or runtime.is_cancelled():
                return ToolResult.fail("The agent is just ending. Try again.")
            time.sleep(0.05)

    def _go_on(self, ended, text, delegation, runtime, *, by_user, coordinator) -> ToolResult:
        kept = delegation.transcript(ended.id)
        if not isinstance(kept, DelegatedTranscript) or not kept.message_records:
            return ToolResult.fail(
                "What this agent did is no longer kept, so it cannot go on. Start a new one with everything it needs to know."
            )
        try:
            definition, llm, tools = self._kind(ended.agent)
        except ValueError as exc:
            return ToolResult.fail(f"Subagent {ended.agent!r} cannot go on: {exc}. Tell the user.")
        model = str(getattr(llm, "model", "") or "")
        if model != ended.model:
            # What one provider keeps between requests means nothing to another.
            kept = without_provider_state(kept)
        record = delegation.reopen_task(
            ended.id, root_turn_id=runtime.capabilities.scope.root_turn_id, requested_steps=self._child_max_steps, model=model,
        )
        delegation.note_next_round(ended.id, text, by_user)
        emit_task(runtime, record)
        depth = self._depth + 1
        max_depth = min(self._max_depth, delegation.limits()["max_depth"])
        can_delegate = definition is None and depth < max_depth
        return ChildRun(
            self._runner, record, delegation, runtime,
            # What came too late for the round before is read now.
            prompt="\n\n".join([*delegation.take_messages(ended.id), text]),
            llm=llm,
            tools=self._with_agent_tools(tools, depth, max_depth) if can_delegate else tools,
            place=Place(*delegation.place()),
            definition=definition,
            can_delegate=can_delegate,
            transcript=kept,
            coordinator=coordinator,
        ).start(background=delegation.submit_background is not None)

    def spawn_tool(self) -> Tool:
        tool = Tool(
            name=SPAWN_AGENT,
            description=SPAWN_AGENT_DESCRIPTION,
            parameters=SPAWN_AGENT_PARAMETERS,
            call=self.spawn,
            access_descriptor=lambda args: ToolAccess(
                frozenset({"execution_control"}),
                subject=str(args.get("task") or ""),
                risk_flags=("starts_agent_execution",),
                reason=(
                    f"start the user-defined subagent {args['agent']}" if args.get("agent")
                    else "start a child Agent execution"
                ),
            ),
            is_concurrency_safe=lambda args: True,
            execution_timeout=self._child_timeout,
            required_capabilities=frozenset({"execution", "delegation"}),
        )
        return with_agents(tool, self._definitions, self._base_tools)

    def message_tool(self) -> Tool:
        return Tool(
            name=MESSAGE_AGENT,
            description=(
                "Tell a subagent you started something more: a correction, or further work. A running one reads it "
                "after its current step. One that has ended, in whatever way, goes on in the background with everything "
                "it did and read before, and you are told when it ends. Prefer this to a new subagent when "
                "the work builds on what that one already knows. When you need its answer in this reply, wait for it with wait_agent."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "agent_task_id": AGENT_ID,
                    "message": {
                        "type": "string", "minLength": 1, "maxLength": 4_000,
                        "description": "What it should know or do. It remembers its own work but still sees none of yours.",
                    },
                },
                "required": ["agent_task_id", "message"],
                "additionalProperties": False,
            },
            call=self.message,
            defer_to_model=True,
            access_descriptor=lambda args: ToolAccess(
                frozenset({"execution_control"}),
                subject=str(args.get("message") or ""),
                risk_flags=("starts_agent_execution",),
                reason="give a delegated agent more to do",
            ),
            is_concurrency_safe=lambda args: True,
            execution_timeout=self._child_timeout,
            required_capabilities=frozenset({"delegation"}),
        )


def without_provider_state(kept: DelegatedTranscript) -> DelegatedTranscript:
    return replace(kept, message_records=[
        replace(record, message={key: value for key, value in record.message.items() if key != "provider_state"})
        for record in kept.message_records
    ])


def make_spawn_agent_tool(
    llm: ILLMProvider,
    base_tools: Sequence[Tool],
    *,
    depth: int = 0,
    max_depth: int = DEFAULT_MAX_DEPTH,
    child_max_steps: int = DEFAULT_CHILD_MAX_STEPS,
    child_timeout: float = DEFAULT_CHILD_TIMEOUT,
    render_subagents: bool = True,
    permission_workflow: AuthorizationWorkflow | None = None,
    publisher: EventPublisher | None = None,
    permission_service=None,
    request_log: RequestLog | None = None,
    definitions: IAgentDefinitions | None = None,
) -> Tool:
    return _Children(
        llm, base_tools, depth=depth, max_depth=max_depth, child_max_steps=child_max_steps,
        child_timeout=child_timeout, definitions=definitions,
        runner=ChildRunner(render_subagents, permission_workflow, publisher, permission_service, request_log),
    ).spawn_tool()


def _get_agent_tree(arguments: dict[str, Any], runtime: ToolRuntime) -> ToolResult:
    capabilities = runtime.capabilities
    delegation = capabilities.delegation if capabilities is not None else None
    if capabilities is None or delegation is None:
        return ToolResult.fail("get_agent_tree requires delegation capability")
    include_all = bool(arguments.get("include_all_turns", False))
    return ToolResult.success({
        "root_turn_id": capabilities.scope.root_turn_id,
        "limits": delegation.limits(),
        "tasks": public_agent_tree(delegation.tree(
            None if include_all else capabilities.scope.root_turn_id
        )),
    })


get_agent_tree_tool = Tool(
    name="get_agent_tree",
    description=(
        "Read the child-Agent control-plane tree: lifecycle, usage, and result summaries. "
        "Defaults to the current user turn; include all turns when debugging history."
    ),
    parameters={
        "type": "object",
        "properties": {"include_all_turns": {"type": "boolean", "default": False}},
        "required": [],
        "additionalProperties": False,
    },
    call=_get_agent_tree,
    access_descriptor=lambda args: ToolAccess.internal_read(
        reason="read the Agent control-plane tree"
    ),
    is_concurrency_safe=lambda args: True,
    required_capabilities=frozenset({"delegation"}),
    defer_to_model=True,
)


def build_agent_tools(
    llm: ILLMProvider,
    base_tools: Sequence[Tool],
    *,
    depth: int = 0,
    max_depth: int = DEFAULT_MAX_DEPTH,
    child_max_steps: int = DEFAULT_CHILD_MAX_STEPS,
    child_timeout: float = DEFAULT_CHILD_TIMEOUT,
    render_subagents: bool = True,
    permission_workflow: AuthorizationWorkflow | None = None,
    enable_scheduling: bool = False,
    publisher: EventPublisher | None = None,
    permission_service=None,
    request_log: RequestLog | None = None,
    definitions: IAgentDefinitions | None = None,
) -> list[Tool]:
    if depth < 0 or max_depth < 1 or depth > max_depth:
        raise ValueError("requires 0 <= depth <= max_depth and max_depth >= 1")
    tools = list(base_tools)
    if depth < max_depth:
        children = _Children(
            llm, base_tools, depth=depth, max_depth=max_depth, child_max_steps=child_max_steps,
            child_timeout=child_timeout, definitions=definitions,
            runner=ChildRunner(render_subagents, permission_workflow, publisher, permission_service, request_log),
        )
        tools.append(children.spawn_tool())
        # Only the main agent goes on with what it started: a subagent has the result of its own at once.
        if depth == 0:
            tools += [children.message_tool(), merge_agent_tool]
    # 只有 root 读取全树；子 Agent 只通过自己的 spawn 结果观察直接孩子。
    if depth == 0:
        tools.extend(agent_tools)
        tools.extend(command_tools)
        if enable_scheduling:
            # Rarely used: named by tool_search, not stubbed on every request.
            tools.extend(replace(tool, defer_to_model=True, stub_to_model=False) for tool in schedule_tools)
        tools.append(get_agent_tree_tool)
    return tools
