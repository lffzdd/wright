"""Values shared by the agent run loop and the assembler.

Neither side imports the other through this module.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ...domain.model.agent import AgentProfile, CapabilitySnapshot
from ...domain.model.tool_definition import Tool
from ..tool_execution.dispatch import ToolDispatchService
from .cancellation import CancellationToken
from .context import ContextBuilder


@dataclass
class PreparedTools:
    """The model-facing tool list for one agent, built once before it runs."""

    profile: AgentProfile
    capabilities: CapabilitySnapshot
    tools: list[Tool]
    schemas: list[dict]
    names: dict[str, str]
    # Whether the agent uses its long-term memory.
    memory: bool = True
    # Whether it is told the instructions of the project.
    project: bool = True
    # Whether it is told how to go about changing code, as subagents are: a main agent has instructions that say so.
    habits: bool = False


class ToolSource(Protocol):
    """Tools that can change while the agent runs, such as those of MCP servers."""

    def changed(self, *, new_turn: bool = False) -> PreparedTools | None:
        """The whole new tool list, or None when nothing changed since the last call.

        ``new_turn``: also take up what may only change between turns.
        """
        ...

    def unavailable(self) -> list[tuple[str, str]]:
        """Configured servers whose tools are missing now, with their status."""
        ...


@dataclass
class AgentComponents:
    """Per-Agent collaborators assembled outside the Agent behavior object."""

    cancellation: CancellationToken
    context_builder: ContextBuilder
    tool_dispatcher: ToolDispatchService

    @property
    def executor(self) -> ToolDispatchService:
        return self.tool_dispatcher
