"""What a repository keeps for coding agents in general: ``.claude`` and ``.agents`` in the project.

Many repositories already hold skills, commands and subagents there. They are read
like those of a plugin, which has the same layout, but keep their plain names.
Hooks and settings in these folders are not used: they would run programs that
nobody approved for Wright.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

from ...core.logger import get_logger
from ...domain.model.agent.definition import AgentEntry
from ...domain.model.skills import SkillDefinition
from .plugin_files import read_agent_files
from .plugins import file_stamps

logger = get_logger(__name__)

SHARED_FOLDERS = (".claude", ".agents")
_READ = ("skills", "commands", "agents")


class SharedFolders:
    """The skills and subagents of these folders; for one name the first folder wins."""

    def __init__(self, project: Path) -> None:
        self.project = project.expanduser().resolve()
        self._lock = threading.RLock()
        self._stamp: tuple | None = None
        self._skills: dict[str, SkillDefinition] = {}
        self._agents: dict[str, AgentEntry] = {}
        self._problems: tuple[str, ...] = ()

    def skills(self) -> list[SkillDefinition]:
        with self._lock:
            self._refresh()
            return list(self._skills.values())

    def agents(self) -> list[AgentEntry]:
        with self._lock:
            self._refresh()
            return list(self._agents.values())

    def problems(self) -> tuple[str, ...]:
        with self._lock:
            self._refresh()
            return self._problems

    def stamp(self) -> tuple:
        """Changes when one of the files does. Other parts of ``.claude`` can be huge, such as worktrees."""
        return tuple(
            row for folder in SHARED_FOLDERS for kind in _READ
            for row in file_stamps(Path(os.path.realpath(self.project / folder / kind)))
        )

    def _refresh(self) -> None:
        stamp = self.stamp()
        if stamp == self._stamp:
            return
        self._skills, self._agents, problems = {}, {}, []
        for name in SHARED_FOLDERS:
            folder = self.project / name
            if not folder.is_dir():
                continue
            skills, agents, found = read_agent_files(folder, self.project)
            for skill in skills:
                self._skills.setdefault(skill.id, skill)
            for entry in agents:
                self._agents.setdefault(entry.name, entry)
            problems += [f"{name}/{problem}" for problem in found]
        self._problems = tuple(problems)
        self._stamp = stamp
        for problem in problems:
            logger.warning("%s", problem)


__all__ = ["SHARED_FOLDERS", "SharedFolders"]
