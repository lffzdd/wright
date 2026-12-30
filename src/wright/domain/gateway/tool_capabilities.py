"""Bounded operations exposed to one tool call.

These objects are the operations a tool may invoke. They are not the session,
the process registry, the shared task store, or the job scheduler.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .agent_worktrees import AgentWorktrees


@dataclass(frozen=True)
class RunScope:
    """Stable identity of the run currently allowed to invoke a tool."""

    session_id: str
    run_id: str = ""
    root_turn_id: str = ""
    agent_task_id: str | None = None


@dataclass(frozen=True)
class CommandLimits:
    """What the person set for shell commands. Subagents and scheduled runs keep to the same."""

    shown_bytes: int = 8_000  # of one result; the whole output stays readable with shell_output
    hard_timeout: int = 0  # seconds until a command is stopped; zero is never


@dataclass(frozen=True)
class CommandOperations:
    execute: Callable[..., Any]
    get: Callable[..., dict]
    wait: Callable[..., dict]
    terminate: Callable[..., dict]
    list: Callable[..., dict]
    notice: Callable[[str], dict | None]
    # Run something when a command has ended, before anyone waiting for it goes on.
    at_end: Callable[[str, Callable[[], None]], None]
    served_ports: Callable[[], frozenset[int]] = frozenset


@dataclass(frozen=True)
class ArtifactOperations:
    """Store tool output bytes (images) so the next model request can show them."""

    register: Callable[..., Any]
    # The newest images of the conversation, attached or made by tools; oldest first, fewer when there are fewer.
    recent: Callable[[int], list[bytes]] | None = None


@dataclass(frozen=True)
class AgentOperations:
    get: Callable[..., Any]
    wait: Callable[..., Any]
    cancel: Callable[..., tuple]
    tree: Callable[..., list]
    limits: Callable[[], dict]


@dataclass(frozen=True)
class SchedulingOperations:
    """Schedule-shaped callables. The service underneath speaks in jobs."""

    create_job: Callable[..., Any]
    get_job: Callable[..., Any]
    list_jobs: Callable[..., Any]
    pause_job: Callable[..., Any]
    resume_job: Callable[..., Any]
    cancel_job: Callable[..., Any]
    update_job: Callable[..., Any]
    delete_job: Callable[..., Any]
    list_runs: Callable[..., Any]
    get_run: Callable[..., Any]
    cancel_run: Callable[..., Any]


@dataclass(frozen=True)
class DelegationOperations:
    """Closures over the control plane. The plane itself is not an attribute."""

    begin_task: Callable[..., Any]
    finish_task: Callable[..., Any]
    bind_child_session: Callable[..., None]
    add_usage: Callable[..., None]
    request_cancel: Callable[..., None]
    is_cancelled: Callable[[str], bool]
    cancellation_reason: Callable[[str], str]
    share_control_plane: Callable[..., None]
    limits: Callable[[], dict]
    tree: Callable[..., list]
    current_execution_mode: Callable[[], str] | None = None
    submit_background: Callable[..., None] | None = None
    execution_journal_factory: Callable[[str, str], Any] | None = None
    inherit_permissions: Callable[[Any], None] | None = None
    assemble_child: Callable[..., Any] | None = None
    # What the instruction files that apply in a directory say.
    read_instructions: Callable[[Any], str] | None = None
    # Display only: what a delegation did (its live session, then a copy of its records).
    attach_transcript: Callable[[str, Any], None] | None = None
    # The session that delegates, and its directory, project and current folder.
    session_id: str = ""
    place: Callable[[], tuple[Path, Path, Path]] | None = None
    # A delegation that ended can go on, and a running one can be told more.
    get: Callable[[str], Any] | None = None
    transcript: Callable[[str], Any] | None = None
    reopen_task: Callable[..., Any] | None = None
    send_message: Callable[..., bool] | None = None
    note_next_round: Callable[[str, str, bool], None] | None = None
    take_messages: Callable[..., list[str]] = lambda task_id, last=False: []
    message_waiting: Callable[[str], bool] = lambda task_id: False
    stop_listening: Callable[[str], int] = lambda task_id: 0
    cancel_event: Callable[[str], Any] | None = None
    # Directories of their own; None where there is no Git project.
    worktrees: AgentWorktrees | None = None
    set_worktree: Callable[..., Any] | None = None
    # A subagent's shell commands keep to the limits of its parent.
    command_limits: CommandLimits = CommandLimits()


@dataclass(frozen=True)
class ToolCapabilities:
    """Explicit capability set for one executor/run assembly."""

    scope: RunScope
    set_cwd: Callable[..., None] | None = None
    plan_manager: Any = None
    commands: CommandOperations | None = None
    agents: AgentOperations | None = None
    scheduling: SchedulingOperations | None = None
    delegation: DelegationOperations | None = None
    artifacts: ArtifactOperations | None = None
    # A tool result of this conversation as the model got it, by message id.
    recorded_result: Callable[[str], dict[str, Any] | None] | None = None
    # The call that a result answers.
    recorded_call: Callable[[str], dict[str, Any] | None] | None = None

    def restricted(self, required: frozenset[str]) -> ToolCapabilities:
        """Return a call-local view containing only declared operations."""
        return ToolCapabilities(
            scope=self.scope,
            set_cwd=self.set_cwd if "cwd" in required else None,
            plan_manager=self.plan_manager if "plan" in required else None,
            commands=self.commands if "commands" in required else None,
            agents=self.agents if "agents" in required else None,
            scheduling=self.scheduling if "scheduling" in required else None,
            delegation=self.delegation if "delegation" in required else None,
            artifacts=self.artifacts if "artifacts" in required else None,
            recorded_result=self.recorded_result if "recorded_result" in required else None,
            recorded_call=self.recorded_call if "recorded_result" in required else None,
        )


__all__ = [
    "AgentOperations",
    "ArtifactOperations",
    "CommandOperations",
    "DelegationOperations",
    "RunScope",
    "SchedulingOperations",
    "ToolCapabilities",
]
