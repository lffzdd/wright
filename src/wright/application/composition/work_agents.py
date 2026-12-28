"""Works as subagents: what is fitted into the work of a conversation can be started by its name."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from ...domain.gateway.agent_definitions import IAgentDefinitions
from ...domain.gateway.works import IWorks
from ...domain.model.agent.definition import AgentDefinition, AgentEntry
from ...domain.model.tool_definition import Tool
from ...domain.model.work import Work, WorkError

# Gives the tools that are there with these blocks; None follows the settings.
ToolsWith = Callable[[tuple[str, ...] | None], Sequence[Tool]]


class WorkAgents:
    """The subagents defined in files, and in front of them the works fitted into the one that runs.

    A work brings its own blocks, also those the one it is fitted into goes without. Its permissions and its
    sandbox are those of the conversation, as for every subagent.
    """

    def __init__(self, files: IAgentDefinitions | None = None) -> None:
        self._files = files
        self._works: dict[str, Work] = {}
        self._tools: ToolsWith = lambda blocks: ()

    def fit(self, works: Sequence[Work], tools: ToolsWith) -> None:
        """Works are named as the person named them; of two with one name the first counts."""
        self._works = {work.name: work for work in reversed(works)}
        self._tools = tools

    def entries(self) -> list[AgentEntry]:
        fitted = [AgentEntry(name, Path(), self.get(name)) for name in reversed(self._works)]
        return [*fitted, *(entry for entry in (self._files.entries() if self._files else ()) if entry.name not in self._works)]

    def get(self, name: str) -> AgentDefinition:
        work = self._works.get(name)
        if work is None:
            if self._files is None:
                raise ValueError(f"no such agent: {name}")
            return self._files.get(name)
        return AgentDefinition(
            name=work.name, description=work.description or " ".join(work.instructions.split())[:200],
            instructions=work.instructions, path=Path(), offered=tuple(self._tools(work.blocks)), model=work.model,
        )


def fitted_works(works: IWorks | None, work: Work | None) -> tuple[Work, ...]:
    """Those fitted into it as they are now. One that was deleted since is left out."""
    found = []
    for work_id in work.works if work is not None and works is not None else ():
        try:
            found.append(works.get(work_id))
        except WorkError:
            continue
    return tuple(found)


__all__ = ["WorkAgents", "fitted_works"]
