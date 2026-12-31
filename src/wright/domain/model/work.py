"""A work: an agent someone put together from blocks, with a name, to use again and again.

It says what the agent is for (its instructions), which blocks it has and which model it runs on. It never says
anything about permissions or the sandbox: those are the same for every work.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .blocks import from_named, named

# The work that follows the settings: what Wright is without any other.
DEFAULT_WORK = "wright"
WORK_ID_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
WORK_COLORS = ("gray", "blue", "green", "orange", "violet")
MAX_WORK_ID_CHARS = 64
MAX_WORK_NAME_CHARS = 40
MAX_WORK_DESCRIPTION_CHARS = 300
MAX_WORK_INSTRUCTIONS_CHARS = 20_000
MAX_STARTERS = 6
MAX_WORKS = 100
MAX_FITTED_WORKS = 12
MAX_WORK_SOURCES = 200
# What it is kept to within its blocks. Which there are depends on the computer.
WORK_CHOICES = ("knowledge", "servers", "skills")


class WorkError(ValueError):
    """The work is missing or cannot be used."""


@dataclass(frozen=True)
class Starter:
    title: str
    prompt: str


@dataclass(frozen=True)
class Work:
    id: str
    name: str
    description: str = ""
    # The name of a picture the interfaces know, and one of WORK_COLORS.
    icon: str = "cube"
    color: str = "gray"
    instructions: str = ""
    # Empty: the model new conversations use.
    model: str = ""
    effort: str = ""
    # None follows the settings.
    blocks: tuple[str, ...] | None = None
    # The ids of other works fitted into it. It can give them a part of the task, as subagents.
    works: tuple[str, ...] = ()
    # What the knowledge block looks in: ids of sources behind "project:" or "everywhere:". None of them is all.
    knowledge: tuple[str, ...] = ()
    # The MCP servers and the skills it has, by name and by id. Again none of them is all, also those added later.
    servers: tuple[str, ...] = ()
    skills: tuple[str, ...] = ()
    starters: tuple[Starter, ...] = ()
    # Comes with Wright. ``changed``: the user has a version of their own.
    builtin: bool = False
    changed: bool = False

    def snapshot(self) -> dict[str, Any]:
        """What a conversation keeps of it, to go on once the work is gone."""
        return {
            "id": self.id, "name": self.name, "icon": self.icon, "color": self.color, "instructions": self.instructions,
            "blocks": None if self.blocks is None else list(named(self.blocks)), "works": list(self.works),
            "knowledge": list(self.knowledge), "servers": list(self.servers), "skills": list(self.skills),
        }


def draft_snapshot(work: Work) -> dict[str, Any]:
    """A work as it stands on the workbench, unsaved. The conversation keeps to it and does not look for the saved one."""
    return {**work.snapshot(), "draft": True, "model": work.model, "effort": work.effort}


def from_snapshot(value: Mapping[str, Any]) -> Work:
    blocks = value.get("blocks")
    return Work(
        id=str(value.get("id") or DEFAULT_WORK), name=str(value.get("name") or ""), icon=str(value.get("icon") or "cube"),
        color=str(value.get("color") or "gray"), instructions=str(value.get("instructions") or ""),
        blocks=None if blocks is None else from_named(str(name) for name in blocks),
        works=tuple(str(name) for name in value.get("works") or ()),
        **{key: tuple(str(name) for name in value.get(key) or ()) for key in WORK_CHOICES},
    )


__all__ = [
    "DEFAULT_WORK", "MAX_FITTED_WORKS", "MAX_STARTERS", "MAX_WORKS", "MAX_WORK_DESCRIPTION_CHARS", "MAX_WORK_ID_CHARS",
    "MAX_WORK_INSTRUCTIONS_CHARS", "MAX_WORK_NAME_CHARS", "MAX_WORK_SOURCES", "WORK_CHOICES", "WORK_COLORS", "WORK_ID_RE", "Starter", "Work", "WorkError",
    "draft_snapshot", "from_snapshot",
]
