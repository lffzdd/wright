"""Narrow runtime capabilities provided to a tool invocation.

This module is the composition boundary. Tools receive operation objects,
never a Session, a store, a scheduler, or a process registry.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ...domain.gateway.runtime_protocols import ExecutionBackend
from ...domain.gateway.tool_capabilities import (
    AgentOperations,
    ArtifactOperations,
    CommandLimits,
    CommandOperations,
    DelegationOperations,
    RunScope,
    SchedulingOperations,
    ToolCapabilities,
)
from ...domain.model.tool import ArtifactRef
from ...utils.token_counter import tool_image_references
from ..execution.agent_operations import AgentExecution
from ..execution.identity import bind_identity
from ..permission.service import PermissionService
from ..scheduling.service import SchedulingService
from ..session_runtime.live_resources import RuntimeResources

if TYPE_CHECKING:
    from ...domain.model.session import Session
    from ..execution.services import RuntimeServices


@dataclass(frozen=True)
class CapabilityAssembly:
    """The composition result for one executor/runtime boundary."""

    capabilities: ToolCapabilities
    runtime_resources: RuntimeResources | None
    backend: ExecutionBackend
    workspace_dir: Path
    cwd_provider: Callable[[], Path]
    permissions: PermissionService
    egress_guard: Any = None


def _as_its_work(create_job: Callable[..., Any], session: Session | None) -> Callable[..., Any]:
    """What a conversation schedules is done by the work it runs as."""
    def create(**values: Any) -> Any:
        work = str(((session.work if session is not None else None) or {}).get("id") or "")
        if work:
            values["run_config"] = {"work": work, **(values.get("run_config") or {})}
        return create_job(**values)
    return create


def assemble_tool_capabilities(
    session: Session | None,
    services: RuntimeServices | None,
    runtime_resources: RuntimeResources | None,
    *,
    workspace_dir: Path | None = None,
    cwd_provider: Callable[[], Path] | None = None,
    execution_backend: ExecutionBackend | None = None,
    execution_journal_factory: Callable[[str, str], Any] | None = None,
    expose_scheduling: bool = False,
    permissions: PermissionService,
    read_instructions: Callable[[Path], str] | None = None,
) -> CapabilityAssembly:
    """Build explicit capabilities at the application boundary."""

    workspace = Path(workspace_dir or getattr(session, "workspace_dir", None) or Path.cwd()).resolve()
    cwd = cwd_provider or (
        session.get_cwd if session is not None else lambda: workspace
    )
    if execution_backend is None and permissions.backend_factory is None:
        raise ValueError("An execution backend or backend factory must be injected")
    backend = execution_backend or permissions.backend_factory(workspace, cwd)
    if session is None:
        return CapabilityAssembly(
            ToolCapabilities(RunScope("")),
            runtime_resources,
            backend,
            workspace,
            cwd,
            permissions,
        )

    permissions.restore(session, backend)
    active_run = session.active_run()
    scope = RunScope(
        session_id=session.session_id,
        run_id=active_run.run_id if active_run is not None else "",
        root_turn_id=session.agent_root_turn_id,
        agent_task_id=session.agent_task_id,
    )
    identity = (
        runtime_resources.identity
        if runtime_resources is not None and runtime_resources.identity is not None
        else bind_identity(
            session,
            services.durable_store if services is not None else None,
        )
    )
    commands = _command_operations(runtime_resources)
    agent_execution = AgentExecution(session.control_plane, identity)
    agents = AgentOperations(
        get=agent_execution.get,
        wait=agent_execution.wait,
        cancel=agent_execution.cancel,
        tree=lambda root: session.control_plane.tree_summary(root),
        limits=lambda: session.control_plane.config.to_dict(),
    )
    scheduling = None
    if (
        expose_scheduling
        and services is not None
        and services.durable_store is not None
    ):
        store = services.durable_store
        service = SchedulingService(
            store, store, identity, services.job_scheduler
        )
        scheduling = SchedulingOperations(
            create_job=_as_its_work(service.create_job, session),
            get_job=service.get_job,
            list_jobs=service.list_jobs,
            pause_job=service.pause_job,
            resume_job=service.resume_job,
            cancel_job=service.cancel_job,
            update_job=service.update_job,
            delete_job=service.delete_job,
            list_runs=service.list_runs,
            get_run=service.get_run,
            wait_run=service.wait_run,
            cancel_run=service.cancel_run,
        )
    return CapabilityAssembly(
        ToolCapabilities(
            scope=scope,
            set_cwd=lambda path: session.set_cwd(Path(path.value)),
            plan_manager=session.plan_manager,
            commands=commands,
            agents=agents,
            scheduling=scheduling,
            delegation=_delegation(
                session,
                services,
                execution_journal_factory,
                permissions,
                read_instructions or (services.read_instructions if services is not None else None),
                runtime_resources,
            ),
            loop_registry=services.loop_registry if services is not None else None,
            artifacts=(
                ArtifactOperations(
                    register=services.artifact_store.register_bytes,
                    recent=lambda count: _recent_images(session, services, count),
                )
                if services is not None and services.artifact_store is not None
                else None
            ),
        ),
        runtime_resources,
        backend,
        workspace,
        cwd,
        permissions,
        services.egress_guard if services is not None else None,
    )


def _recent_images(session: Session, services: RuntimeServices, count: int) -> list[bytes]:
    found: list[bytes] = []
    for record in reversed(session.message_records):
        message = record.message
        for attachment_id in reversed(message.get("attachments") or []):
            attachment = session.attachments.get(attachment_id)
            if attachment is not None and services.attachment_store is not None:
                found.append(services.attachment_store.read_bytes(attachment))
        for reference in reversed(tool_image_references(message)):
            found.append(services.artifact_store.path_for(ArtifactRef(**reference)).read_bytes())
        if len(found) >= count:
            break
    return found[:count][::-1]


def _command_operations(resources: RuntimeResources | None) -> CommandOperations | None:
    execution = resources.commands if resources is not None else None
    if execution is None:
        return None
    return CommandOperations(
        execute=execution.execute,
        get=execution.get,
        wait=execution.wait,
        terminate=execution.terminate,
        list=execution.list,
        notice=execution.notice,
        at_end=execution.at_end,
        served_ports=execution.served_ports,
    )


def _delegation(session, services, journal_factory, permission_service, read_instructions, resources) -> DelegationOperations:
    control = session.control_plane
    background = services.agent_background if services is not None else None

    def begin_task(**kwargs):
        return control.begin_task(**kwargs)

    def finish_task(*args, **kwargs):
        return control.finish_task(*args, **kwargs)

    def bind_child_session(task_id: str, child_session_id: str) -> None:
        control.bind_child_session(task_id, child_session_id)

    def add_usage(task_id: str, prompt: int, completion: int, total: int, **extra: Any) -> None:
        control.add_usage(task_id, prompt, completion, total, **extra)

    def request_cancel(task_id: str, reason: str) -> None:
        control.request_cancel(task_id, reason)

    def share_control_plane(child, call_id: str = "") -> None:
        child.control_plane = control
        child.execution_mode = session.execution_mode
        child.project_instructions = session.project_instructions
        # The same list, so a server the user turns off is off for running children too.
        child.disabled_mcp_servers = session.disabled_mcp_servers
        child.changes_owner = session.changes_owner or (session.session_id, call_id)

    def submit_background(task_id: str, run) -> None:
        if background is None:
            raise RuntimeError("background agent runtime is not configured")
        background.submit(task_id, run, control)

    return DelegationOperations(
        begin_task=begin_task,
        finish_task=finish_task,
        bind_child_session=bind_child_session,
        add_usage=add_usage,
        request_cancel=request_cancel,
        is_cancelled=lambda task_id: control.is_cancelled(task_id),
        cancellation_reason=lambda task_id: control.cancellation_reason(task_id),
        inherit_permissions=lambda child: child.authorization.bind_parent(session.authorization),
        assemble_child=lambda child, resources, journal: assemble_tool_capabilities(child, None, resources,
            execution_journal_factory=journal, permissions=permission_service, read_instructions=read_instructions),
        read_instructions=read_instructions,
        command_limits=resources.commands.limits if resources is not None and resources.commands else CommandLimits(),
        share_control_plane=share_control_plane,
        attach_transcript=lambda task_id, source: control.attach_transcript(task_id, source),
        limits=lambda: control.config.to_dict(),
        current_execution_mode=lambda: session.execution_mode,
        tree=lambda root_turn_id: control.tree_summary(root_turn_id),
        session_id=session.session_id,
        place=lambda: (session.workspace_dir, session.project_root or session.workspace_dir, session.get_cwd()),
        get=lambda task_id: control.get(task_id),
        transcript=lambda task_id: control.transcript(task_id),
        reopen_task=lambda task_id, **options: control.reopen_task(task_id, **options),
        send_message=lambda task_id, text, **options: control.send_message(task_id, text, **options),
        note_next_round=lambda task_id, text, by_user: control.note_next_round(task_id, text, by_user=by_user),
        take_messages=lambda task_id, last=False: control.take_messages(task_id, last=last),
        message_waiting=lambda task_id: control.message_waiting(task_id),
        stop_listening=lambda task_id: control.stop_listening(task_id),
        cancel_event=lambda task_id: control.cancel_event(task_id),
        worktrees=services.agent_worktrees if services is not None else None,
        set_worktree=lambda task_id, **fields: control.set_worktree(task_id, **fields),
        submit_background=submit_background if background is not None else None,
        execution_journal_factory=journal_factory,
    )


__all__ = ["CapabilityAssembly", "assemble_tool_capabilities"]
