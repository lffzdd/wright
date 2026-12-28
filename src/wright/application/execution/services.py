"""Process-local runtime services shared by an Agent tree.

These are live handles (threads, queues, DB connections), not session state.
They travel with ToolRuntime and are intentionally absent from checkpoints.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..agent import AgentBackgroundRuntime
    from ..scheduling.scheduler import JobScheduler
    from ..session_runtime.goal_clock import GoalClock
    from ..session_runtime.loops import SessionLoopRegistry


@dataclass
class RuntimeServices:
    agent_background: AgentBackgroundRuntime | None = None
    # Shared task database: job definitions, runs, commands, interactions, tool logs.
    durable_store: Any = None
    job_scheduler: JobScheduler | None = None
    loop_registry: SessionLoopRegistry | None = None
    goal_clock: GoalClock | None = None
    # Managed artifact store; tool output images are registered here.
    artifact_store: Any = None
    # What the person attached to the session's messages.
    attachment_store: Any = None
    # Memory egress check (IEgressGuard); None when memory is not assembled.
    egress_guard: Any = None
    # What the instruction files that apply in a directory say; subagents are given it too.
    read_instructions: Callable[[Path], str] | None = None
    # Makes directories of their own for subagents (AgentWorktrees); None where that is not possible.
    agent_worktrees: Any = None
