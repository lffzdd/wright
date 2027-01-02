"""Isolated background execution for one persisted job run.

The REPL thread constructs the session and submits a worker. The scheduler
thread still only writes through its dispatch port and enqueues
``DURABLE_RUN_DUE``.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from wright.application.permission.workflow import AuthorizationWorkflow

from ...common.errors import error_display
from ...core.logger import get_logger
from ...domain.gateway.llm_gateway import ILLMProvider
from ...domain.gateway.scheduling import RunExecution
from ...domain.model.agent import AgentProfile
from ...domain.model.agent.control import AgentControlError, AgentControlPlane
from ...domain.model.blocks import INSTRUCTIONS, PROJECT, from_stored
from ...domain.model.llm import UsageRecord
from ...domain.model.llm.catalog import choose_protocol
from ...domain.model.llm.model_errors import resolve_transport
from ...domain.model.scheduling import JobRun
from ...domain.model.session import Session
from ...domain.model.tool_definition import Tool
from ...domain.model.work import DEFAULT_WORK, WorkError
from ...domain.model.workspace.project import ProjectContext
from ...domain.prompt import SCHEDULED_RUN_INSTRUCTION
from ...infrastructure.storage.project_instructions import ProjectInstructions
from ...infrastructure.tools.mcp_client import McpManager
from ..agent import (
    Agent,
    AgentBackgroundRuntime,
    assemble_agent_components,
    build_agent_tools,
    ensure_system_prompt,
    prepare_model_tools,
)
from ..command.execution import CommandExecution
from ..execution.directory import (
    DirectoryLease,
    bind_directory_work,
    reset_directory_work,
)
from ..execution.identity import bind_identity
from ..execution.roles import tools_for_role
from ..execution.services import RuntimeServices
from ..memory.egress import LazyEgressGuard
from ..models.selection import client_for_model, client_for_work
from ..scheduling.scheduler import JobScheduler
from ..session_runtime.live_resources import RuntimeResources
from ..session_runtime.publisher import open_session_events
from ..tool_execution.capabilities import assemble_tool_capabilities
from .auto_review import auto_reviewer
from .memory_assembly import unattended_egress_guard
from .session_tools import leaves_files_alone, tools_of
from .settings import command_limits, load_settings
from .stores import run_conversations
from .work_agents import (
    WorkAgents,
    default_instructions,
    fitted_works,
    name_of,
    told,
)
from .works import works_store

logger = get_logger(__name__)


class _RunJournal:
    """Appends tool facts for one job run. It does not see the job catalog."""

    def __init__(
        self,
        execution: RunExecution,
        run_id: str,
        *,
        agent_task_id: str = "",
        parent_agent_task_id: str = "",
    ) -> None:
        self._execution = execution
        self.run_id = run_id
        self.agent_task_id = agent_task_id
        self.parent_agent_task_id = parent_agent_task_id
        self.session_run_id = ""
        self._call_keys: dict[str, str] = {}

    def bind_run(self, session_run_id: str) -> None:
        self.session_run_id = str(session_run_id)[:300]
        self.record_event(
            "run_bound",
            {
                "session_run_id": self.session_run_id,
                "agent_task_id": self.agent_task_id,
                "parent_agent_task_id": self.parent_agent_task_id,
            },
            event_key=f"run-bound:{self.agent_task_id}:{self.session_run_id}",
        )

    def child(self, agent_task_id: str, parent_agent_task_id: str = "") -> _RunJournal:
        return _RunJournal(
            self._execution,
            self.run_id,
            agent_task_id=agent_task_id,
            parent_agent_task_id=parent_agent_task_id or self.agent_task_id,
        )

    def record_intent(self, **value: Any) -> None:
        provider_call_id = str(value.get("call_id", ""))
        execution_call_id = self._execution.record_tool_intent(
            run_id=self.run_id,
            agent_task_id=self.agent_task_id,
            session_run_id=self.session_run_id,
            parent_agent_task_id=self.parent_agent_task_id,
            **value,
        )
        self._call_keys[provider_call_id] = execution_call_id
        self.record_event(
            "tool_intent",
            {"call_id": provider_call_id, "execution_call_id": execution_call_id,
             "tool_name": value.get("tool_name", ""), "agent_task_id": self.agent_task_id,
             "session_run_id": self.session_run_id},
            event_key=f"intent:{self.agent_task_id}:{execution_call_id}",
        )

    def mark_started(self, call_id: str) -> None:
        execution_call_id = self._call_keys.get(call_id, call_id)
        self._execution.mark_tool_started(self.run_id, execution_call_id)
        self.record_event(
            "tool_started",
            {"call_id": call_id, "execution_call_id": execution_call_id,
             "agent_task_id": self.agent_task_id},
            event_key=f"started:{self.agent_task_id}:{execution_call_id}",
        )

    def record_result(self, call_id: str, result: dict[str, Any], *, status: str) -> None:
        execution_call_id = self._call_keys.get(call_id, call_id)
        self._execution.record_tool_result(self.run_id, execution_call_id, result, status=status)
        self.record_event(
            "tool_result",
            {"call_id": call_id, "execution_call_id": execution_call_id,
             "status": status, "agent_task_id": self.agent_task_id, "result": result},
            event_key=f"result:{self.agent_task_id}:{execution_call_id}",
        )

    def record_event(
        self, event_type: str, payload: dict[str, Any] | None = None, *, event_key: str = ""
    ) -> str:
        return self._execution.record_run_event(
            self.run_id,
            event_type,
            {
                **(payload or {}),
                "agent_task_id": self.agent_task_id,
                "parent_agent_task_id": self.parent_agent_task_id,
            },
            event_key=event_key,
        )

# How many finished runs of a project can still be opened; one that was opened is a session like any other.
RUN_CONVERSATIONS_KEPT = 200

# Isolated workers start at depth=1 and may spawn one leaf helper.
DURABLE_MAX_DEPTH = 2


_UNATTENDED_DENY_NOTE = (
    "durable run is unattended and cannot prompt for confirmation"
)


@dataclass(frozen=True)
class JobLaunch:
    run_id: str
    task_id: str
    session: Session
    tool_names: tuple[str, ...]


def _durable_base_tools(base_tools: Sequence[Tool]) -> list[Tool]:
    return tools_for_role(base_tools, "durable")


def _durable_root_turn_id(run_id: str) -> str:
    return f"durable:{run_id}"


def _user_prompt_for_run(scheduler: JobScheduler, run_id: str) -> str:
    event = scheduler.runtime_event(run_id)
    task = event.get("task") if isinstance(event.get("task"), dict) else {}
    prompt = str(task.get("prompt") or task.get("name") or "durable task").strip()
    trigger_type = str(task.get("trigger_type") or "")
    trigger_payload = task.get("trigger_payload") or {}
    # That its time came, or that a person started it, says nothing about the work.
    if trigger_type in {"once", "interval", "cron"} and int(task.get("attempt") or 0) <= 1:
        return prompt
    meta = json.dumps(
        {
            "trigger_type": trigger_type,
            "trigger_payload": trigger_payload,
            "attempt": task.get("attempt"),
            "max_retries": task.get("max_retries"),
        },
        ensure_ascii=False,
        default=repr,
    )
    return f"{prompt}\n\n<durable-trigger>\n{meta}\n</durable-trigger>"


def _commit_job_run(
    *,
    scheduler: JobScheduler,
    execution: RunExecution,
    control: AgentControlPlane,
    run_id: str,
    task_id: str,
    session: Session,
    final_answer: str | None,
    task_status: str,
    error: str,
    failure: tuple[str, dict[str, str]] = ("", {}),
) -> JobRun:
    current = execution.get_run(run_id)
    if current.terminal:
        finished = current
    else:
        if current.cancel_requested:
            status = "cancelled"
            error = current.cancel_reason or error or "run cancelled"
        elif task_status == "cancelled":
            status = "cancelled"
        elif task_status == "completed" and final_answer is not None:
            status, error = "completed", ""
        else:
            status = "failed"
            if not error:
                error = f"autonomous Agent ended with run status={session.current_run_status()}"
        finished = scheduler.finish_run(
            run_id, status=status, result=final_answer or "", error=error,
        )
    control.finish_task(
        task_id,
        status=finished.status if finished.terminal else "failed",
        steps_used=session.step_count,
        result=finished.result if finished.terminal else "",
        error=finished.error,
        error_code=failure[0] if finished.status == "failed" else "",
        error_params=failure[1] if finished.status == "failed" else {},
    )
    return finished


def _keep_conversation(session: Session, name: str, error: str) -> None:
    """Save what the run did, so that it can be opened. The run counts as it ended even if this fails."""
    try:
        session.mark_failed(error)  # does nothing to a run that has ended
        store = run_conversations(session.project_root or session.workspace_dir)
        store.save(session.as_conversation(name))
        store.keep_newest(RUN_CONVERSATIONS_KEPT)
    except Exception:
        logger.warning("could not keep the conversation of run %s", session.session_id, exc_info=True)


def run_leaves_files_alone(execution: RunExecution, run_id: str, tools: Sequence[Tool], manager: McpManager) -> bool:
    """Whether a run is done by a work that cannot change files, and so need not wait for the directory."""
    try:
        work = works_store().get(str(execution.get_run(run_id).run_config.get("work") or ""))
    except Exception:  # also without a work; the launch reports what is wrong with one
        return False
    if work.blocks is None or work.works:
        return False
    return leaves_files_alone(tools_of(tools, work.blocks, work), work.blocks, manager)


def launch_job_run(
    *,
    run_id: str,
    execution: RunExecution,
    root_session: Session | None = None,
    workspace_dir=None,
    project_context: ProjectContext | None = None,
    control_plane: AgentControlPlane | None = None,
    scheduler: JobScheduler,
    llm: ILLMProvider,
    base_tools: Sequence[Tool],
    every_tool: Sequence[Tool] | None = None,
    permission_service,
    background_runtime: AgentBackgroundRuntime,
    lifecycle: Any = None,
    services: RuntimeServices,
    max_steps: int = 50,
    max_depth: int = DURABLE_MAX_DEPTH,
    directory_coordinator: Any = None,
    directory_lease: DirectoryLease | None = None,
) -> JobLaunch | None:
    """Construct an isolated job-run session on the REPL thread and return.

    The worker runs in the shared background pool. Callers must not wait.
    A successful launch transfers the caller's lease to the worker. On
    failure or an empty return the caller still owns it.
    ``every_tool`` are those of all blocks: a work that does the run picks its own.
    ``execution`` is only the run log for this launch, not the job catalog.
    """

    run = execution.get_run(run_id)
    if run.status != "dispatched":
        return None
    configured_steps = run.run_config.get("max_steps")
    if configured_steps is not None:
        max_steps = int(configured_steps)
    execution.start_run(run_id, owner_id=scheduler.host_id)
    works, work = works_store(), None
    if work_id := str(run.run_config.get("work") or ""):
        try:
            work = works.get(work_id)
        except WorkError as exc:
            # Not done by another in its place, which may have tools this one goes without.
            scheduler.finish_run(run_id, status="failed", error=f"work unavailable: {exc}")
            return None
        if work.blocks is not None:
            base_tools = tools_of(base_tools if every_tool is None else every_tool, work.blocks, work)
    root_turn_id = _durable_root_turn_id(run_id)
    execution.set_run_root_turn(run_id, root_turn_id)

    if root_session is None and workspace_dir is None:
        raise ValueError("durable run requires workspace_dir when no source Session exists")
    # Automation configuration is a persisted run snapshot.  Do not mutate a
    # host-shared client when a task selected a model: concurrent durable runs
    # must retain their own selection.  Retargeting a copy gives it its own
    # SDK client when the model belongs to another provider.
    try:
        run_llm = client_for_model(llm, str(run.run_config.get("model") or (work.model if work else "")))
    except ValueError as exc:
        scheduler.finish_run(run_id, status="failed", error=f"model unavailable: {exc}")
        return None
    run_llm = client_for_work(run_llm, work_id or DEFAULT_WORK)
    if work is not None and work.effort:
        run_llm.reasoning_effort = work.effort
    configured_transport = run.run_config.get("transport")
    if configured_transport:
        route = getattr(run_llm, "route", None)
        try:
            run_llm.transport_name = (
                choose_protocol(route, str(configured_transport)) if route is not None
                else resolve_transport(run_llm.base_url, str(configured_transport))
            )
        except ValueError as exc:
            scheduler.finish_run(run_id, status="failed", error=f"model unavailable: {exc}")
            return None
    control = control_plane or (
        root_session.control_plane if root_session is not None else AgentControlPlane()
    )
    prompt = run.prompt.strip() or run.job_name or "durable task"
    try:
        record = control.begin_task(
            root_turn_id=root_turn_id,
            parent_id=None,
            tool_call_id=run_id,
            depth=1,
            task=prompt,
            requested_steps=max_steps,
            max_depth=max_depth,
        )
    except AgentControlError as exc:
        scheduler.finish_run(
            run_id,
            status="failed",
            error=f"AgentControlError: {exc}",
        )
        raise

    if record.status != "running":
        scheduler.finish_run(
            run_id,
            status="failed",
            error=record.error or "control plane did not start durable task",
        )
        return None

    permission_workflow = AuthorizationWorkflow()

    root_journal = _RunJournal(
        execution, run_id, agent_task_id=record.id
    )

    def child_journal_factory(agent_task_id: str, parent_agent_task_id: str):
        return root_journal.child(agent_task_id, parent_agent_task_id)

    work_agents = WorkAgents()
    fitted = fitted_works(works, work)
    work_agents.fit(
        fitted,
        lambda one: _durable_base_tools(
            base_tools if one.blocks is None else tools_of(every_tool or base_tools, one.blocks, one),
        ),
    )
    child_tools = build_agent_tools(
        llm,
        _durable_base_tools(base_tools),
        depth=1,
        max_depth=min(max_depth, control.config.max_depth),
        render_subagents=False,
        permission_workflow=permission_workflow,
        enable_scheduling=False,
        permission_service=permission_service,
        definitions=work_agents,
    )
    inherited_mode = root_session.execution_mode if root_session is not None else "sandbox"
    child_session = Session.create(
        initial_goal=prompt,
        workspace_dir=(root_session.workspace_dir if root_session is not None else workspace_dir),
        max_steps=record.step_budget,
        execution_mode=inherited_mode,
        session_id=run_id,
    )
    if project_context is not None:
        child_session.project_root = project_context.project_root
        child_session.relocate(project_context)
    else:
        child_session.project_root = root_session.project_root if root_session is not None else workspace_dir
    child_session.work = None if work is None else work.snapshot()
    if work is not None and work.blocks is not None:
        child_session.project_instructions = PROJECT in work.blocks
    elif root_session is not None:
        child_session.project_instructions = root_session.project_instructions
    else:
        child_session.project_instructions = PROJECT in from_stored(load_settings(workspace_dir).tools.blocks)
    # Those of a run without blocks of its own.
    usual = root_session.blocks if root_session is not None and root_session.blocks is not None else from_stored(
        load_settings(child_session.workspace_dir).tools.blocks)
    child_session.reasoning_effort = (work.effort if work else "") or child_session.reasoning_effort
    # Whoever continues the conversation goes on with the model that had it.
    child_session.model_name = getattr(run_llm, "model", None)
    child_session.llm_transport = getattr(run_llm, "transport_name", None)
    child_session.authorization.bind_parent(root_session.authorization if root_session is not None else None)
    # Nobody is there to ask. In auto mode the reviewer alone decides, and what
    # it would leave to the user does not run.
    permission_workflow.reviewer = auto_reviewer(
        lambda: child_session, run_llm, project_root=child_session.project_root, scheduled=True,
    )
    child_session.control_plane = control
    child_session.agent_task_id = record.id
    child_session.agent_root_turn_id = root_turn_id
    control.bind_child_session(record.id, child_session.session_id)

    def cancelled() -> bool:
        if execution.is_cancel_requested(run_id):
            reason = (
                execution.get_run(run_id).cancel_reason
                or "durable run cancelled"
            )
            control.request_cancel(record.id, reason)
            return True
        return control.is_cancelled(record.id)

    def observe_usage(usage: UsageRecord) -> None:
        control.add_usage(
            record.id,
            usage.prompt_tokens,
            usage.completion_tokens,
            usage.total_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            cache_write_tokens=usage.cache_write_tokens,
            reasoning_tokens=usage.reasoning_tokens,
            cost_usd=usage.cost_usd,
            unpriced_requests=usage.unpriced_requests,
        )

    durable_commands = CommandExecution(
        child_session,
        bind_identity(child_session),
        allow_background=False,
        limits=command_limits(load_settings(child_session.project_root).tools),
    )
    read_instructions = ProjectInstructions()
    instructions = read_instructions(child_session.workspace_dir)
    child_assembly = assemble_tool_capabilities(
        child_session,
        None,
        RuntimeResources(child_session.session_id, commands=durable_commands),
        execution_journal_factory=child_journal_factory,
        permissions=permission_service,
        read_instructions=read_instructions,
    )
    # Unattended runs get the same egress check. With no one to ask, a hit
    # skips that call; the deterministic layers run, the model judge does not.
    child_assembly = replace(
        child_assembly,
        egress_guard=LazyEgressGuard(unattended_egress_guard),
    )
    durable_profile = AgentProfile(
        "durable",
        max_steps=record.step_budget,
        allow_delegation=max_depth > 1,
        work_name=name_of(work),
        # Last, as the rules before it and the preset's own may say to ask.
        work_instructions="\n\n".join(filter(None, (told(
            work, fitted if max_depth > 1 else (), default_instructions(works),
            None if work is not None and work.blocks is not None else INSTRUCTIONS in usual,
        ), SCHEDULED_RUN_INSTRUCTION))),
    )
    durable_prepared = replace(
        prepare_model_tools(child_session, child_tools, durable_profile), project=child_session.project_instructions,
    )
    ensure_system_prompt(
        child_session, durable_prepared, None, project_instructions=instructions, permissions=child_assembly.permissions,
    )
    child_events = open_session_events(child_session)
    child_components = assemble_agent_components(
        session_state=child_session,
        events=child_events,
        prepared=durable_prepared,
        assembly=child_assembly,
        permission_workflow=permission_workflow,
        cancellation_check=cancelled,
        allow_background_tasks=False,
        lifecycle=lifecycle,
        execution_journal=root_journal,
    )
    child_agent = Agent(
        run_llm,
        child_session,
        child_events,
        durable_prepared,
        child_assembly,
        components=child_components,
        max_consecutive_invalid=3,
        usage_observer=observe_usage,
        lifecycle=lifecycle,
        services=None,
        execution_journal=root_journal,
        execution_journal_factory=child_journal_factory,
        project_instructions=instructions,
        read_instructions=read_instructions,
    )
    user_prompt = _user_prompt_for_run(scheduler, run_id)

    def run_durable() -> None:
        final_answer: str | None = None
        task_status = "failed"
        error = ""
        failure: tuple[str, dict[str, str]] = ("", {})
        token = None
        if directory_lease is not None and directory_coordinator is not None:
            token = bind_directory_work(directory_coordinator, directory_lease)
        try:
            final_answer = child_agent.run(
                user_prompt, max_steps=record.step_budget
            )
            if (
                execution.is_cancel_requested(run_id)
                or control.is_cancelled(record.id)
            ):
                task_status = "cancelled"
                error = (
                    execution.get_run(run_id).cancel_reason
                    or control.cancellation_reason(record.id)
                    or "durable run cancelled"
                )
            elif final_answer is None:
                task_status = "failed"
                error = child_agent.last_error or (
                    f"autonomous Agent ended with session status={child_session.current_run_status()}"
                )
                failure = child_session.run_failure()
            else:
                task_status, error = "completed", ""
        except Exception as exc:
            final_answer = None
            task_status, error = (
                "failed",
                f"{type(exc).__name__}: {exc}",
            )
            failure = error_display(exc)
        finally:
            if token is not None:
                reset_directory_work(token)
            if directory_lease is not None:
                directory_lease.release()
            durable_commands.close()
            # Before the run counts as finished, so whoever sees that can open it.
            _keep_conversation(child_session, run.job_name, error)
            finished = _commit_job_run(
                scheduler=scheduler,
                execution=execution,
                control=control,
                run_id=run_id,
                task_id=record.id,
                session=child_session,
                final_answer=final_answer,
                task_status=task_status,
                error=error,
                failure=failure,
            )
            try:
                root_journal.record_event(
                    "run_finished",
                    {
                        "status": finished.status,
                        "result": finished.result,
                        "error": finished.error,
                    },
                    event_key="run-finished",
                )
            except Exception:
                # The terminal SQLite Run row remains authoritative; a
                # notification history failure cannot cause a second run.
                logger.error("could not append durable run_finished history", exc_info=True)

    try:
        background_runtime.submit(
            record.id,
            run_durable,
            control,
            done_event="DURABLE_RUN_FINISHED",
            done_payload=run_id,
        )
    except Exception as exc:
        durable_commands.close()
        control.finish_task(
            record.id, status="failed", steps_used=0, error=str(exc)
        )
        scheduler.finish_run(run_id, status="failed", error=str(exc))
        raise

    return JobLaunch(
        run_id=run_id,
        task_id=record.id,
        session=child_session,
        tool_names=tuple(tool.name for tool in child_tools),
    )
