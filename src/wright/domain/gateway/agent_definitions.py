"""The user-defined subagents that spawn_agent can start by name."""

from __future__ import annotations

from typing import Protocol

from ..model.agent.definition import AgentDefinition, AgentEntry


class IAgentDefinitions(Protocol):
    def entries(self) -> list[AgentEntry]:
        """Every name on disk, the broken ones included, as they are now."""
        ...

    def get(self, name: str) -> AgentDefinition:
        """Read one definition now; raises ``AgentDefinitionError``."""
        ...
