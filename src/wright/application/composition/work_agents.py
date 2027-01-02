"""Works as subagents: what is fitted into the work of a conversation can be started by its name."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from ...core.logger import get_logger
from ...domain.gateway.agent_definitions import IAgentDefinitions
from ...domain.gateway.works import IWorks
from ...domain.model.agent.definition import AgentDefinition, AgentEntry
from ...domain.model.blocks import INSTRUCTIONS, PROJECT
from ...domain.model.tool_definition import Tool
from ...domain.model.work import DEFAULT_WORK, Work, WorkError
from ...domain.prompt import work_section
from ...utils.token_counter import estimate_tokens

logger = get_logger(__name__)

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
            instructions=told(work), path=Path(), offered=tuple(self._tools(work)), model=work.model,
            project_instructions=None if work.blocks is None else PROJECT in work.blocks,
        )


def fitted_works(works: IWorks | None, work: Work | None) -> tuple[Work, ...]:
    """Those fitted into it as they are now. One that was deleted since is left out."""
    return works_of(works, work.works if work is not None else ())


def works_of(works: IWorks | None, work_ids: Sequence[str]) -> tuple[Work, ...]:
    found = []
    for work_id in work_ids if works is not None else ():
        try:
            found.append(works.get(work_id))
        except WorkError:
            continue
    return tuple(found)


def name_of(work: Work | None) -> str:
    """What the user calls it; empty for the default, also where that is being tried out."""
    return work.name if work is not None and work.id != DEFAULT_WORK else ""


def default_instructions(works: IWorks | None) -> str:
    """What an agent without a work is told."""
    try:
        return works.get(DEFAULT_WORK).instructions if works is not None else ""
    except WorkError as exc:
        logger.warning("the instructions of the default cannot be read: %s", exc)
        shipped = works.shipped(DEFAULT_WORK) if works is not None else None
        return shipped.instructions if shipped else ""


_THERE_ARE = "The user put these agents here to do their kind of work for you:"
_WHEN = (
    "When the request, or a part of it, is that kind of work, give it to the one it belongs to with spawn_agent, its name "
    "as agent, instead of doing that part yourself. Answer yourself what is only talk about the work, such as whether you "
    "can do it or what to choose; once the user wants it done, have it done, and choose what they leave open. "
    "One that already worked in this conversation goes on, by its agent_task_id, so that it knows what came before; start "
    "another only for work at the same time or when the user wants a fresh start. Do the rest yourself, and look at what "
    "comes back before you pass it on."
)


def instruction_tokens(work: Work) -> int:
    """What its instructions cost in every request, without the lines that name the works fitted into it."""
    text = "\n".join(filter(None, (work.instructions.strip(), *((_THERE_ARE, _WHEN) if work.works else ()))))
    return estimate_tokens(work_section(name_of(work), text)) if text else 0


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


def told(work: Work | None, fitted: Sequence[Work] = (), default: str = "", on: bool | None = None) -> str:
    """What an agent is told of its instructions, or without a work of ``default``. ``on``: whether it has that block."""
    if on is None:
        on = work is None or work.blocks is None or INSTRUCTIONS in work.blocks
    if work is None:
        return default if on else ""
    return instructions_with(work if on else replace(work, instructions=""), fitted)


def weigh_instructions(view: dict[str, Any], work: Work) -> None:
    """What they cost depends on the work, which the blocks know nothing of."""
    row = next(row for row in view["blocks"] if row["id"] == INSTRUCTIONS)
    row["tokens"] = row["prompt_tokens"] = instruction_tokens(work)


def _described(work: Work) -> str:
    return work.description or " ".join(work.instructions.split())[:200]


__all__ = [
    "WorkAgents", "default_instructions", "fitted_works", "instruction_tokens", "instructions_with", "mention_tokens", "name_of", "told",
    "weigh_instructions", "works_of",
]
