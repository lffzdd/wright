"""Run one delegated agent in a session of its own, the first time and every time it is told to go on."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ...common.errors import error_display
from ...core.logger import get_logger
from ...domain.gateway.llm_gateway import ILLMProvider
from ...domain.gateway.request_log import RequestLog
from ...domain.gateway.tool_capabilities import DelegationOperations
from ...domain.model.agent import AgentProfile
from ...domain.model.agent.control import AgentTaskRecord, result_preview
from ...domain.model.agent.definition import AgentDefinition
from ...domain.model.llm import UsageRecord
from ...domain.model.session import DelegatedTranscript, Session, worktree_note
from ...domain.model.session.interrupted import recover_interrupted_tool_calls
from ...domain.model.tool import ToolResult
from ...domain.model.tool_definition import Tool
from ...domain.model.tool_runtime import ToolRuntime
from ...domain.model.workspace.project import ProjectContext
from ..command.execution import CommandExecution
from ..command.own_shell import OwnShell
from ..execution.directory import (
    DirectoryExecutionCoordinator,
    DirectoryLease,
    current_directory_binding,
)
from ..execution.identity import bind_identity
from ..permission.workflow import AuthorizationWorkflow
from ..session_runtime.events import EventScope, SessionEvents
from ..session_runtime.live_resources import RuntimeResources
from ..session_runtime.publisher import EventPublisher, open_session_events
from ..tool_execution.agent_tools import agent_execution_view, agent_failure_display
from ..tool_execution.capabilities import assemble_tool_capabilities
from .assembly import (
    assemble_agent_components,
    ensure_system_prompt,
    prepare_model_tools,
)
from .runner import Agent

logger = get_logger(__name__)

_PROGRESS_CHARS = 6_000
_SETUP_SECONDS = 1_200
_SETUP_OUTPUT_CHARS = 2_000


def progress_note(messages: Sequence[dict[str, Any]]) -> str:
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


def emit_task(runtime: ToolRuntime, record: AgentTaskRecord) -> None:
    if runtime.emit_progress is not None:
        runtime.emit_progress(task_event(record))


def task_event(record: AgentTaskRecord) -> dict[str, Any]:
    """How a delegation is going, for interfaces."""
    return {
        "type": "agent_task",
        "task_id": record.id,
        "parent_id": record.parent_id,
        "tool_call_id": record.tool_call_id,
        "depth": record.depth,
        "task": record.task,
        "title": record.title,
        "status": record.status,
        "steps": record.steps_used,
        "agent": record.agent,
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
        "rounds": record.rounds,
        "worktree": record.worktree,
        "changed_files": list(record.changed_files),
    }


def _keep_transcript(delegation: DelegationOperations, task_id: str, source: Any) -> None:
    """Record what the child did; never fails the delegation."""
    if delegation.attach_transcript is None:
        return
    try:
        delegation.attach_transcript(task_id, source)
    except Exception:
        logger.warning("could not keep the transcript of %s", task_id, exc_info=True)


def worktree_of(record: AgentTaskRecord, project_root: Path) -> ProjectContext | None:
    """The directory of its own that a delegation has now."""
    if not record.worktree:
        return None
    return ProjectContext(
        project_root=project_root, execution_root=Path(record.worktree), environment="worktree",
        base_commit=record.base_commit, branch_name=record.branch,
    )


@dataclass(frozen=True)
class Place:
    """Where a child works."""

    workspace: Path
    project_root: Path
    cwd: Path


@dataclass(frozen=True)
class ChildRunner:
    """What every child of one agent has in common."""

    render: bool = True
    permission_workflow: AuthorizationWorkflow | None = None
    publisher: EventPublisher | None = None
    permission_service: Any = None
    request_log: RequestLog | None = None


@dataclass
class ChildRun:
    """One round of one delegation, from its record to its result."""

    runner: ChildRunner
    record: AgentTaskRecord
    delegation: DelegationOperations
    runtime: ToolRuntime
    prompt: str
    llm: ILLMProvider
    tools: Sequence[Tool]
    place: Place
    definition: AgentDefinition | None = None
    can_delegate: bool = False
    # What it did in earlier rounds.
    transcript: DelegatedTranscript | None = None
    # For a round that no turn started: where to wait for the directory.
    coordinator: DirectoryExecutionCoordinator | None = None
    _new_worktree: bool = field(default=False, init=False)
    _start_steps: int = field(default=0, init=False)
    _earlier_steps: int = field(default=0, init=False)
    _lease: DirectoryLease | None = field(default=None, init=False)

    def start(self, *, background: bool) -> ToolResult:
        """Run it here and return its result, or hand it to a worker and return at once."""
        self._earlier_steps = self.record.steps_used
        try:
            self._isolate()
            self._prepare()
        except Exception as exc:
            logger.warning("subagent %s could not start", self.record.id, exc_info=True)
            return self._could_not_start(f"the subagent could not start: {exc}")
        self._hold_directory()
        if not background:
            return self._run()
        if self.delegation.submit_background is None:
            return self._could_not_start("Current session has no background Agent runtime")
        # Said before it starts: a quick one could have ended by the time it is on its way.
        launched = agent_execution_view(self.record)
        try:
            self.delegation.submit_background(self.record.id, self._run)
        except Exception as exc:
            return self._could_not_start(str(exc))
        launched["message"] = (
            "Delegation is running in the background. You are told when it ends. Use "
            "wait_agent or cancel_agent, or spawn_agent to tell it more, with this agent_task_id before that."
        )
        return ToolResult.success(launched)

    # Before it runs

    def _isolate(self) -> None:
        """Give a child that asked for one its own directory, unless it still has it."""
        if not self.record.isolated:
            return
        worktrees = self.delegation.worktrees
        if worktrees is None:
            raise RuntimeError("subagents cannot have a directory of their own here")
        context = worktree_of(self.record, self.place.project_root)
        if context is None or not context.execution_root.is_dir():
            context = worktrees.create(self.place.workspace, f"{self.delegation.session_id}-{self.record.id}")
            self.delegation.set_worktree(
                self.record.id, path=str(context.execution_root), branch=str(context.branch_name),
                base_commit=str(context.base_commit),
            )
            self._new_worktree = True
        # The same folder of the project as the agent that started it, where that is there too.
        inside = (
            context.execution_root / self.place.cwd.relative_to(self.place.workspace)
            if self.place.cwd.is_relative_to(self.place.workspace) else context.execution_root
        )
        self.place = Place(
            context.execution_root, self.place.project_root, inside if inside.is_dir() else context.execution_root,
        )

    def _prepare(self) -> None:
        record, delegation, runner = self.record, self.delegation, self.runner
        steps = record.step_budget - self._earlier_steps
        session = Session.create(initial_goal=record.task, workspace_dir=self.place.workspace, max_steps=steps)
        # Parent execution mode and the shared control plane are bound before
        # grants are inherited or any child permission snapshot is taken.
        # Its changes belong to the call that asked for them.
        delegation.share_control_plane(session, self.runtime.tool_call_id or record.tool_call_id)
        if self.definition is not None and self.definition.project_instructions is not None:
            session.project_instructions = self.definition.project_instructions
        session.project_root = self.place.project_root
        if record.isolated:
            session.environment, session.base_commit = "worktree", record.base_commit
            session.branch_name = record.branch
            # They are changes of the session once they are merged.
            session.records_changes = False
        if delegation.inherit_permissions is not None:
            # Live authorization inheritance. One-call grants never become child authorization state.
            delegation.inherit_permissions(session)
        session.agent_task_id = record.id
        session.agent_root_turn_id = record.root_turn_id
        session.set_cwd(self.place.cwd)
        if self.transcript is not None:
            session.take_up(self.transcript)
            recover_interrupted_tool_calls(session)
        self._start_steps = session.step_count
        self.session = session
        delegation.bind_child_session(record.id, session.session_id)
        _keep_transcript(delegation, record.id, session)

        journal_factory = delegation.execution_journal_factory
        journal = journal_factory(record.id, record.parent_id or "") if journal_factory is not None else None
        events = (
            SessionEvents(runner.publisher, scope=EventScope(depth=record.depth, task_id=record.id))
            if runner.render and runner.publisher is not None else None
        )
        self.commands = CommandExecution(
            session, bind_identity(session), allow_background=False, limits=delegation.command_limits,
        )
        resources = RuntimeResources(session.session_id, commands=self.commands)
        assembly = delegation.assemble_child(session, resources, journal_factory) if delegation.assemble_child else (
            assemble_tool_capabilities(
                session, None, resources, execution_journal_factory=journal_factory, permissions=runner.permission_service,
            )
        )
        self._assembly = assembly
        profile = AgentProfile(
            "child", max_steps=steps, allow_delegation=self.can_delegate,
            agent_instructions=self.definition.instructions if self.definition else "",
        )
        prepared = replace(prepare_model_tools(session, self.tools, profile), project=session.project_instructions, habits=True)
        instructions = delegation.read_instructions(session.workspace_dir) if delegation.read_instructions else ""
        ensure_system_prompt(session, prepared, None, project_instructions=instructions, permissions=assembly.permissions)
        # Approvals go to the same person and rules, but on the child's stream and
        # labelled with it, so a prompt never looks like the parent's own call.
        workflow = runner.permission_workflow
        if workflow is not None and events is not None:
            workflow = workflow.for_agent(
                notify_phase=events.on_tool_phase,
                origin={"agent_task_id": record.id, "agent_depth": record.depth},
                cancelled=self._cancelled,
            )
        events = events or open_session_events(session)
        components = assemble_agent_components(
            session_state=session,
            events=events,
            prepared=prepared,
            assembly=assembly,
            permission_workflow=workflow,
            cancellation_check=self._cancelled,
            allow_background_tasks=False,
            lifecycle=self.runtime.lifecycle,
            execution_journal=journal,
        )
        self.agent = Agent(
            self.llm,
            session,
            events,
            prepared,
            assembly,
            components=components,
            max_consecutive_invalid=3,
            usage_observer=self._observe_usage,
            lifecycle=self.runtime.lifecycle,
            services=None,
            execution_journal=journal,
            execution_journal_factory=journal_factory,
            # The parent's log: each child request is kept beside the parent's, under its own id.
            request_log=runner.request_log,
            project_instructions=instructions,
            read_instructions=delegation.read_instructions,
            agent_type=self.definition.name if self.definition else "",
        )
        self.agent.interjection_inbox = _ChildInbox(delegation, record.id)

    def _hold_directory(self) -> None:
        """Keep the directory of the turn that started it, also after that turn. One of its own needs no turn."""
        binding = current_directory_binding()
        if binding is None or self.record.isolated:
            return
        self._lease = binding.coordinator.retain(
            binding.lease.lease_id,
            kind="subagent",
            holder_id=self.record.id,
            session_id=self.session.session_id,
            label=f"subagent {self.record.id}",
        )

    def _wait_for_directory(self) -> None:
        if self._lease is not None or self.record.isolated or self.coordinator is None:
            return
        self._lease = self.coordinator.join(
            self.place.workspace, beside=self.delegation.session_id, kind="subagent", holder_id=self.record.id,
            session_id=self.session.session_id, label=f"subagent {self.record.id}",
            cancel=self.delegation.cancel_event(self.record.id),
        )

    def _could_not_start(self, error: str) -> ToolResult:
        self._let_go()
        self.delegation.stop_listening(self.record.id)
        if self._new_worktree:
            self._settle_worktree()
        finished = self.delegation.finish_task(self.record.id, status="failed", steps_used=self._earlier_steps, error=error)
        emit_task(self.runtime, finished)
        return ToolResult.fail(finished.error, data=agent_execution_view(finished))

    # While it runs

    def _cancelled(self) -> bool:
        if self.runtime.is_cancelled():
            reason = self.runtime.get_cancellation_reason() or "parent_cancelled"
            self.delegation.request_cancel(self.record.id, reason)
            return True
        return self.delegation.is_cancelled(self.record.id)

    def _steps(self) -> int:
        return self._earlier_steps + self.session.step_count - self._start_steps

    def _observe_usage(self, usage: UsageRecord) -> None:
        self.delegation.add_usage(
            self.record.id,
            usage.prompt_tokens,
            usage.completion_tokens,
            usage.total_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            cache_write_tokens=usage.cache_write_tokens,
            reasoning_tokens=usage.reasoning_tokens,
            cost_usd=usage.cost_usd,
            unpriced_requests=usage.unpriced_requests,
            steps_used=self._steps(),
        )
        emit_task(self.runtime, self.record)

    def _run(self) -> ToolResult:
        try:
            return self._run_to_the_end()
        finally:
            self._let_go()

    def _run_to_the_end(self) -> ToolResult:
        delegation, record = self.delegation, self.record
        answer, error_code, error_params = None, "", {}
        prompt = self.prompt
        try:
            self._wait_for_directory()
            if self.record.isolated and self._new_worktree:
                prompt = worktree_note(self._set_up()) + prompt
            while True:
                answer = self.agent.run(prompt, max_steps=record.step_budget - self._steps())
                status, error = self._outcome(answer)
                left = record.step_budget - self._steps()
                # What arrived while it wrote its answer starts the next thing it does.
                messages = delegation.take_messages(record.id, last=True) if status == "completed" and left > 0 else []
                if not messages:
                    break
                prompt = "\n\n".join(messages)
            if status == "failed":
                error_code, error_params = self.session.run_failure()
        except Exception as exc:
            answer = None
            status, error = "failed", f"Child Agent error: {type(exc).__name__}: {exc}"
            error_code, error_params = error_display(exc)
            if delegation.cancellation_reason(record.id):
                status, error = "cancelled", delegation.cancellation_reason(record.id)
        unread = delegation.stop_listening(record.id)
        if status != "completed" and not answer:
            answer = progress_note(self.session.messages)
        # Freeze what it did before anyone hears it ended, so a reader never sees half of it.
        _keep_transcript(delegation, record.id, DelegatedTranscript.of(self.session))
        # Keep the task live until its process tree has been cleaned up.
        # Root execution-mode changes use this liveness boundary.
        self.commands.close()
        self._settle_worktree()
        finished = delegation.finish_task(
            record.id, status=status, steps_used=self._steps(),
            result=answer or "", error=error, error_code=error_code, error_params=error_params,
        )
        emit_task(self.runtime, finished)
        view = agent_execution_view(finished)
        if unread:
            view["unread_messages"] = unread
        if finished.status != "completed":
            return ToolResult.fail(error or finished.error, data=view, display=agent_failure_display(finished))
        return ToolResult.success(view)

    def _outcome(self, answer: str | None) -> tuple[str, str]:
        reason = self.delegation.cancellation_reason(self.record.id)
        runtime_reason = self.runtime.get_cancellation_reason()
        if runtime_reason == "timeout":
            return "timed_out", "Child Agent exceeded parent tool deadline"
        if reason or self.runtime.is_cancelled():
            return "cancelled", reason or runtime_reason or "Child Agent cancelled"
        if answer is None:
            return "failed", (
                f"Child Agent did not finish (status={self.session.current_run_status()}, "
                f"steps={self._steps()}/{self.record.step_budget})"
            )
        return "completed", ""

    def _set_up(self) -> str:
        """Run what the project needs in a new directory. Returns what the child should know of it."""
        note = (
            "You work in a directory of your own, a copy of the project as it is now. Your changes are merged into the "
            "main directory later; do not commit or merge them yourself.\n\n"
        )
        if self.transcript is not None:
            note = "This is a new copy of the project; your earlier changes were merged or there were none. " + note
        command, status = self.delegation.worktrees.setup_command()
        if status != "approved":
            return note
        failed = "did not run"
        deadline = threading.Event()
        timer = threading.Timer(_SETUP_SECONDS, deadline.set)
        timer.daemon = True
        timer.start()
        try:
            outcome = self.commands.execute(
                execution=OwnShell(self._assembly.backend, self.session),
                command=command, timeout=_SETUP_SECONDS, run_in_background=False, allow_background=False,
                emit_output=None, is_cancelled=lambda: deadline.is_set() or self._cancelled(),
                root_turn_id="", run_id="", access_scope=None, set_cwd=None,
            )
            if outcome.ok:
                return note
            failed = "failed: " + str((outcome.data or {}).get("output") or outcome.err)[-_SETUP_OUTPUT_CHARS:]
        except Exception as exc:
            logger.warning("the setup of a subagent's worktree failed", exc_info=True)
            failed = f"failed: {exc}"
        finally:
            timer.cancel()
        return f"{note}The project's setup command for new worktrees ({command}) {failed}\n\n"

    # After it ran

    def _settle_worktree(self) -> None:
        """Note what it changed in its own directory, and remove one without changes."""
        context = worktree_of(self.record, self.place.project_root)
        worktrees = self.delegation.worktrees
        if context is None or worktrees is None:
            return
        try:
            changed = worktrees.changed_files(context)
            if changed:
                self.delegation.set_worktree(
                    self.record.id, path=self.record.worktree, branch=self.record.branch,
                    base_commit=self.record.base_commit, changed_files=changed,
                )
                return
            worktrees.remove(context)
            self.delegation.set_worktree(self.record.id)
        except Exception:
            # It stays, with whatever is in it.
            logger.warning("could not look at the worktree of %s", self.record.id, exc_info=True)

    def _let_go(self) -> None:
        if (commands := getattr(self, "commands", None)) is not None:
            commands.close()
        lease, self._lease = self._lease, None
        if lease is not None:
            lease.release()


class _ChildInbox:
    """What a running child is told, for the loop that also takes the user's messages to the main agent."""

    def __init__(self, delegation: DelegationOperations, task_id: str) -> None:
        self._delegation = delegation
        self._task_id = task_id

    def interjection_waiting(self) -> bool:
        return self._delegation.message_waiting(self._task_id)

    def take_interjections(self) -> list[dict[str, Any]]:
        return [{"prompt": text} for text in self._delegation.take_messages(self._task_id)]

    def interjection_delivered(self, command_id: str, message_index: int) -> None: ...

    def interjection_rejected(self, command_id: str, reason: str) -> None: ...


__all__ = ["ChildRun", "ChildRunner", "Place", "emit_task", "progress_note", "worktree_of"]
