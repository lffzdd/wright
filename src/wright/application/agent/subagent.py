"""Sub-Agent execution adapter backed by the shared Agent control plane."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from wright.application.permission.workflow import AuthorizationWorkflow

from ...common.errors import error_display
from ...core.logger import get_logger
from ...domain.gateway.agent_definitions import IAgentDefinitions
from ...domain.gateway.llm_gateway import ILLMProvider
from ...domain.gateway.request_log import RequestLog
from ...domain.model.agent import AgentProfile, CapabilityError
from ...domain.model.agent.control import (
    AgentControlError,
    AgentTaskRecord,
    result_preview,
)
from ...domain.model.agent.definition import AgentDefinition
from ...domain.model.llm import UsageRecord
from ...domain.model.session import DelegatedTranscript, Session
from ...domain.model.tool import ToolAccess, ToolResult
from ...domain.model.tool_definition import Tool
from ...domain.model.tool_names import SPAWN_AGENT
from ...domain.model.tool_runtime import ToolRuntime
from ..command.execution import CommandExecution
from ..execution.directory import current_directory_binding
from ..execution.identity import bind_identity
from ..execution.roles import tools_for_role
from ..models.selection import client_for_model
from ..session_runtime.events import EventScope, SessionEvents
from ..session_runtime.live_resources import RuntimeResources
from ..session_runtime.publisher import EventPublisher, open_session_events
from ..tool_execution.agent_tools import (
    agent_execution_view,
    agent_failure_display,
    agent_tools,
    public_agent_tree,
)
from ..tool_execution.capabilities import assemble_tool_capabilities
from ..tool_execution.command_control import command_tools
from ..tool_execution.schedule import schedule_tools
from .assembly import (
    assemble_agent_components,
    ensure_system_prompt,
    prepare_model_tools,
)
from .runner import Agent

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
                "If true, launch the isolated agent and return its agent_task_id "
                "immediately. agent_task_id identifies this delegation, not a "
                "reusable Agent instance."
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
    "agent_task_id identifies this delegation, not a reusable Agent. "
    "Use get_agent, wait_agent, or cancel_agent with that id. "
    "run_in_background=true is root-only; you are told when it ends, with its result, both while you work and after your reply."
)


# Room for the descriptions of user-defined subagents on every request.
_CATALOG_CHARS = 2_500
_MIN_DESCRIPTION_CHARS = 20


def _tools_of(definition: AgentDefinition | None, tools: Sequence[Tool]) -> list[Tool]:
    """The tools a subagent gets, never more than its definition names."""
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

    Read once, when the tool is built, so the tool list stays the same for the
    whole session. Broken ones are named too: asked for one, the model gets the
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


_AGENT_PARAMETER = {
    "type": "string",
    "description": "Name of a defined subagent. Leave out for a general subagent.",
}


_PROGRESS_CHARS = 6_000


def _progress_note(messages: Sequence[dict[str, Any]]) -> str:
    """What a child that stopped early had done, so the parent need not redo it."""
    lines: list[str] = []
    for message in messages:
        role = message.get("role")
        content = message.get("content")
        text = content.strip() if isinstance(content, str) else ""
        if role == "assistant":
            if text:
                lines.append(text)
            for call in message.get("tool_calls") or []:
                function = call.get("function") or {}
                lines.append(f"- called {function.get('name', '?')} {str(function.get('arguments', ''))[:200]}")
        elif role == "tool" and text:
            lines.append(f"  -> {text[:300]}")
    if not lines:
        return ""
    body = "\n".join(lines)
    if len(body) > _PROGRESS_CHARS:
        body = "...\n" + body[-_PROGRESS_CHARS:]
    return "Stopped before finishing. Work done so far:\n" + body


logger = get_logger(__name__)


def _keep_transcript(delegation: Any, task_id: str, source: Any) -> None:
    """Record what the child did for display; never fails the delegation."""
    attach = getattr(delegation, "attach_transcript", None)
    if attach is None:
        return
    try:
        attach(task_id, source)
    except Exception:
        logger.warning("could not keep the transcript of %s", task_id, exc_info=True)


def _emit(runtime: ToolRuntime, record: AgentTaskRecord) -> None:
    if runtime.emit_progress is not None:
        runtime.emit_progress({
            "type": "agent_task",
            "task_id": record.id,
            "parent_id": record.parent_id,
            "tool_call_id": record.tool_call_id,
            "depth": record.depth,
            "task": record.task,
            "title": record.title,
            "status": record.status,
            "steps": record.steps_used,
            "step_budget": record.step_budget,
            "started_at": record.started_at,
            "ended_at": record.ended_at,
            "usage": record.total_tokens,
            "prompt_tokens": record.prompt_tokens,
            "cache_read_tokens": record.cache_read_tokens,
            "cost_usd": record.cost_usd,
            "error": record.error[:500],
            "error_code": record.error_code,
            "error_params": dict(record.error_params),
            "result": result_preview(record.result),
        })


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
    if depth < 0 or max_depth < 1 or depth >= max_depth:
        raise ValueError("spawn_agent requires 0 <= depth < max_depth")
    if child_max_steps < 1:
        raise ValueError("child_max_steps must be > 0")
    if child_timeout <= 0:
        raise ValueError("child_timeout must be > 0")
    catalog = _definition_catalog(definitions, base_tools)

    def _call(arguments: dict[str, Any], runtime: ToolRuntime) -> ToolResult:
        task = arguments["task"].strip()
        run_in_background = bool(arguments.get("run_in_background", False))
        capabilities = runtime.capabilities
        delegation = capabilities.delegation if capabilities is not None else None
        execution = runtime.execution
        if (
            capabilities is None
            or execution is None
            or delegation is None
        ):
            return ToolResult.fail("spawn_agent requires delegation capability")
        if run_in_background and capabilities.scope.agent_task_id is not None:
            return ToolResult.fail("Child Agents cannot launch background Agents")
        # Checked before the task exists: a definition that cannot be honoured in
        # full starts nothing, rather than a subagent with more tools than it allows.
        name = str(arguments.get("agent") or "").strip()
        definition: AgentDefinition | None = None
        child_llm = llm
        try:
            if name:
                if definitions is None:
                    raise ValueError("no subagents are defined here")
                definition = definitions.get(name)
                if definition.model:
                    child_llm = client_for_model(llm, definition.model)
            child_base_tools = _tools_of(definition, base_tools)
        except ValueError as exc:
            return ToolResult.fail(
                f"Subagent {name!r} was not started: {exc}. Tell the user; do not give this "
                "task to a general subagent instead unless they agree, because it may have more tools."
            )
        child_depth = depth + 1
        effective_max_depth = min(max_depth, delegation.limits()["max_depth"])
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
                depth=child_depth,
                task=task,
                title=str(arguments.get("title") or ""),
                requested_steps=child_max_steps,
                max_depth=effective_max_depth,
            )
        except AgentControlError as exc:
            return ToolResult.fail(
                f"AgentControlError: {exc}",
                data={"status": "rejected", "reason": str(exc)},
            )

        _emit(runtime, record)
        if record.status != "running":
            return ToolResult.fail(record.error, data=agent_execution_view(record))

        # A user-defined subagent does its own work: it cannot start others.
        can_delegate = definition is None and child_depth < effective_max_depth
        child_tools = child_base_tools if not can_delegate else build_agent_tools(
            llm,
            child_base_tools,
            depth=child_depth,
            max_depth=effective_max_depth,
            child_max_steps=child_max_steps,
            child_timeout=child_timeout,
            render_subagents=render_subagents,
            permission_workflow=permission_workflow,
            publisher=publisher,
            permission_service=permission_service,
            request_log=request_log,
        )

        workspace_dir = Path(access_scope.origin)
        child_session = Session.create(
            initial_goal=task,
            workspace_dir=workspace_dir,
            max_steps=record.step_budget,
            # Live authorization inheritance is bound below. One-call grants
            # never become child authorization state.
        )
        # Parent execution mode and the shared control plane are bound before
        # grants are inherited or any child permission snapshot is taken.
        delegation.share_control_plane(child_session, runtime.tool_call_id)
        child_session.project_root = access_scope.project_root or workspace_dir
        if delegation.inherit_permissions is not None:
            delegation.inherit_permissions(child_session)
        child_session.agent_task_id = record.id
        child_session.agent_root_turn_id = root_turn_id
        try:
            child_session.set_cwd(Path(parent_cwd.value))
        except Exception as exc:
            finished = delegation.finish_task(
                record.id,
                status="failed",
                steps_used=0,
                error=f"could not set child cwd: {type(exc).__name__}: {exc}",
            )
            _emit(runtime, finished)
            return ToolResult.fail(finished.error, data=agent_execution_view(finished))
        delegation.bind_child_session(record.id, child_session.session_id)
        _keep_transcript(delegation, record.id, child_session)

        child_journal = None
        journal_factory = delegation.execution_journal_factory
        if journal_factory is not None:
            try:
                child_journal = journal_factory(
                    record.id, capabilities.scope.agent_task_id or ""
                )
            except Exception as exc:
                finished = delegation.finish_task(
                    record.id, status="failed", steps_used=0,
                    error=f"could not create child execution journal: {exc}",
                )
                _emit(runtime, finished)
                return ToolResult.fail(finished.error, data=agent_execution_view(finished))

        child_events = (
            SessionEvents(
                publisher,
                scope=EventScope(depth=child_depth, task_id=record.id),
            )
            if render_subagents and publisher is not None
            else None
        )

        def cancelled() -> bool:
            if runtime.is_cancelled():
                reason = runtime.get_cancellation_reason() or "parent_cancelled"
                delegation.request_cancel(record.id, reason)
                return True
            return delegation.is_cancelled(record.id)

        def observe_usage(usage: UsageRecord) -> None:
            delegation.add_usage(
                record.id,
                usage.prompt_tokens,
                usage.completion_tokens,
                usage.total_tokens,
                cache_read_tokens=usage.cache_read_tokens,
                cache_write_tokens=usage.cache_write_tokens,
                reasoning_tokens=usage.reasoning_tokens,
                cost_usd=usage.cost_usd,
                unpriced_requests=usage.unpriced_requests,
                steps_used=child_session.step_count,
            )
            _emit(runtime, record)

        child_commands = CommandExecution(
            child_session,
            bind_identity(child_session),
            allow_background=False,
            limits=delegation.command_limits,
        )
        child_resources = RuntimeResources(child_session.session_id, commands=child_commands)
        child_assembly = delegation.assemble_child(child_session, child_resources, journal_factory) if delegation.assemble_child else assemble_tool_capabilities(
            child_session, None, child_resources, execution_journal_factory=journal_factory, permissions=permission_service)
        child_profile = AgentProfile(
            "child", max_steps=record.step_budget, allow_delegation=can_delegate,
            agent_instructions=definition.instructions if definition else "",
        )
        child_prepared = prepare_model_tools(child_session, child_tools, child_profile)
        instructions = delegation.read_instructions(child_session.workspace_dir) if delegation.read_instructions else ""
        ensure_system_prompt(
            child_session, child_prepared, None, project_instructions=instructions, permissions=child_assembly.permissions,
        )
        child_events_for_agent = child_events or open_session_events(child_session)
        # Approvals go to the same person and rules, but on the child's stream and
        # labelled with it, so a prompt never looks like the parent's own call.
        child_workflow = (
            permission_workflow.for_agent(
                notify_phase=child_events.on_tool_phase,
                origin={"agent_task_id": record.id, "agent_depth": child_depth},
                cancelled=cancelled,
            )
            if permission_workflow is not None and child_events is not None
            else permission_workflow
        )
        child_components = assemble_agent_components(
            session_state=child_session,
            events=child_events_for_agent,
            prepared=child_prepared,
            assembly=child_assembly,
            permission_workflow=child_workflow,
            cancellation_check=cancelled,
            allow_background_tasks=False,
            lifecycle=runtime.lifecycle,
            execution_journal=child_journal,
        )
        child_agent = Agent(
            child_llm,
            child_session,
            child_events_for_agent,
            child_prepared,
            child_assembly,
            components=child_components,
            max_consecutive_invalid=3,
            usage_observer=observe_usage,
            lifecycle=runtime.lifecycle,
            services=None,
            execution_journal=child_journal,
            execution_journal_factory=journal_factory,
            # The parent's log: each child request is kept beside the parent's, under its own id.
            request_log=request_log,
            project_instructions=instructions,
            read_instructions=delegation.read_instructions,
            agent_type=definition.name if definition else "",
        )

        def run_child() -> ToolResult:
            try:
                return _run_child_body()
            finally:
                child_commands.close()
                release_child_lease()

        def _run_child_body() -> ToolResult:
            error_code, error_params = "", {}
            try:
                final_answer = child_agent.run(task, max_steps=record.step_budget)
                cancellation_reason = delegation.cancellation_reason(record.id)
                runtime_reason = runtime.get_cancellation_reason()
                if runtime_reason == "timeout":
                    task_status, error = "timed_out", "Child Agent exceeded parent tool deadline"
                elif cancellation_reason or runtime.is_cancelled():
                    task_status = "cancelled"
                    error = cancellation_reason or runtime_reason or "Child Agent cancelled"
                elif final_answer is None:
                    task_status = "failed"
                    error = (f"Child Agent did not finish (status={child_session.current_run_status()}, "
                             f"steps={child_session.step_count}/{record.step_budget})")
                    error_code, error_params = child_session.run_failure()
                else:
                    task_status, error = "completed", ""
            except Exception as exc:
                final_answer = None
                task_status, error = "failed", f"Child Agent error: {type(exc).__name__}: {exc}"
                error_code, error_params = error_display(exc)

            if task_status != "completed" and not final_answer:
                final_answer = _progress_note(child_session.messages)
            # Freeze what it did before anyone hears it ended, so a reader never sees half of it.
            _keep_transcript(delegation, record.id, DelegatedTranscript.of(child_session))
            # Keep the task live until its process tree has been cleaned up.
            # Root execution-mode changes use this liveness boundary.
            child_commands.close()
            finished = delegation.finish_task(
                record.id, status=task_status, steps_used=child_session.step_count,
                result=final_answer or "", error=error, error_code=error_code, error_params=error_params,
            )
            _emit(runtime, finished)
            view = agent_execution_view(finished)
            if finished.status != "completed":
                return ToolResult.fail(error or finished.error, data=view, display=agent_failure_display(finished))
            return ToolResult.success(view)

        binding = current_directory_binding()
        child_lease = None
        if binding is not None:
            child_lease = binding.coordinator.retain(
                binding.lease.lease_id,
                kind="subagent",
                holder_id=record.id,
                session_id=child_session.session_id,
                label=f"subagent {record.id}",
            )

        def release_child_lease() -> None:
            if child_lease is not None:
                child_lease.release()

        if run_in_background:
            if delegation.submit_background is None:
                child_commands.close()
                release_child_lease()
                finished = delegation.finish_task(
                    record.id, status="failed", steps_used=0,
                    error="Current session has no background Agent runtime",
                )
                _emit(runtime, finished)
                return ToolResult.fail(finished.error, data=agent_execution_view(finished))
            try:
                delegation.submit_background(record.id, run_child)
            except Exception as exc:
                child_commands.close()
                release_child_lease()
                finished = delegation.finish_task(
                    record.id, status="failed", steps_used=0, error=str(exc)
                )
                _emit(runtime, finished)
                return ToolResult.fail(finished.error, data=agent_execution_view(finished))
            launched = agent_execution_view(record)
            launched["message"] = (
                "Delegation is running in the background. You are told when it ends. Use get_agent, "
                "wait_agent, or cancel_agent with this agent_task_id before that."
            )
            return ToolResult.success(launched)
        return run_child()

    return Tool(
        name=SPAWN_AGENT,
        description=SPAWN_AGENT_DESCRIPTION + catalog,
        parameters=SPAWN_AGENT_PARAMETERS if not catalog else {
            **SPAWN_AGENT_PARAMETERS,
            "properties": {"agent": _AGENT_PARAMETER, **SPAWN_AGENT_PARAMETERS["properties"]},
        },
        call=_call,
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
        execution_timeout=child_timeout,
        required_capabilities=frozenset({"execution", "delegation"}),
    )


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
        tools.append(
            make_spawn_agent_tool(
                llm,
                base_tools,
                depth=depth,
                max_depth=max_depth,
                child_max_steps=child_max_steps,
                child_timeout=child_timeout,
                render_subagents=render_subagents,
                permission_workflow=permission_workflow,
                publisher=publisher,
                permission_service=permission_service,
                request_log=request_log,
                definitions=definitions,
            )
        )
    # 只有 root 读取全树；子 Agent 只通过自己的 spawn 结果观察直接孩子。
    if depth == 0:
        tools.extend(agent_tools)
        tools.extend(command_tools)
        if enable_scheduling:
            # Rarely used: named by tool_search, not stubbed on every request.
            tools.extend(replace(tool, defer_to_model=True, stub_to_model=False) for tool in schedule_tools)
        tools.append(get_agent_tree_tool)
    return tools
