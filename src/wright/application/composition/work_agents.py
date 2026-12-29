"""Works as subagents: what is fitted into the work of a conversation can be started by its name."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from ...domain.gateway.agent_definitions import IAgentDefinitions
from ...domain.gateway.works import IWorks
from ...domain.model.agent.definition import AgentDefinition, AgentEntry
from ...domain.model.blocks import PROJECT
from ...domain.model.tool_definition import Tool
from ...domain.model.work import Work, WorkError
from ...utils.token_counter import estimate_tokens

# Gives the tools that a work has.
ToolsWith = Callable[[Work], Sequence[Tool]]


class WorkAgents:
    """The subagents defined in files, and in front of them the works fitted into the one that runs.

    A work brings its own blocks, also those the one it is fitted into goes without. Its permissions and its
    sandbox are those of the conversation, as for every subagent.
    """

    def __init__(self, files: IAgentDefinitions | None = None) -> None:
        self._files = files
        self._works: dict[str, Work] = {}
        self._tools: ToolsWith = lambda work: ()

    def fit(self, works: Sequence[Work], tools: ToolsWith) -> None:
        """``tools`` gives those of a work. Works are named as the person named them; of two with one name the first counts."""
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
            name=work.name, description=_described(work),
            instructions=work.instructions, path=Path(), offered=tuple(self._tools(work)), model=work.model,
            project_instructions=None if work.blocks is None else PROJECT in work.blocks,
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


_THERE_ARE = "The user put these agents here to do their kind of work for you:"
_WHEN = (
    "When the request, or a part of it, is that kind of work, start the one it belongs to with spawn_agent, its name "
    "as agent, instead of doing that part yourself, also when it is small. Do the rest yourself, and look at what "
    "comes back before you pass it on."
)


def instruction_tokens(work: Work) -> int:
    """What its instructions cost in every request, without the lines that name the works fitted into it."""
    text = "\n".join(filter(None, (work.instructions.strip(), *((_THERE_ARE, _WHEN) if work.works else ()))))
    return estimate_tokens(text) if text else 0


def mention_tokens(work: Work) -> int:
    """What naming it costs the work it is fitted into: once in the instructions, once in ``spawn_agent``."""
    return 2 * estimate_tokens(f"- {work.name}: {_described(work)}")


def instructions_with(work: Work | None, fitted: Sequence[Work]) -> str:
    """What the main agent is told: the work's own instructions, and when to call on those fitted into it.

    The list in ``spawn_agent`` alone is not enough: a model then does everything itself unless one is named.
    """
    if work is None or not fitted:
        return work.instructions if work is not None else ""
    lines = [_THERE_ARE, *(f"- {item.name}: {_described(item)}" for item in fitted), _WHEN]
    return "\n\n".join(filter(None, (work.instructions.strip(), "\n".join(lines))))


def _described(work: Work) -> str:
    return work.description or " ".join(work.instructions.split())[:200]


__all__ = ["WorkAgents", "fitted_works", "instruction_tokens", "instructions_with", "mention_tokens"]
