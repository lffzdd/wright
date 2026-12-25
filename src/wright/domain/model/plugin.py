"""A plugin: a folder that brings skills, subagents, MCP servers and hooks along.

The layout is the one Claude Code plugins use, so those can be installed as they
are. What a plugin brings carries the plugin's name (``release:notes``), so two
plugins never get in each other's way and none replaces what the person wrote.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .agent.definition import AgentEntry
from .claude_hooks import ClaudeHook
from .skills import SkillDefinition

PLUGIN_NAME_RE = re.compile(r"[a-z0-9]+(?:[-_.][a-z0-9]+)*")
MAX_PLUGIN_NAME_CHARS = 64
# By which a plugin's files name its own folder.
ROOT_VARIABLES = ("CLAUDE_PLUGIN_ROOT", "WRIGHT_PLUGIN_ROOT")
DATA_VARIABLES = ("CLAUDE_PLUGIN_DATA", "WRIGHT_PLUGIN_DATA")


class PluginError(ValueError):
    """The plugin cannot be installed or changed. The text is for the person."""


class PluginChoiceError(PluginError):
    """The source lists several plugins and none was named."""

    def __init__(self, message: str, names: tuple[str, ...]) -> None:
        super().__init__(message)
        self.names = names


@dataclass(frozen=True)
class InstalledPlugin:
    """One entry of the list of installed plugins."""

    name: str
    root: Path
    # What the person named, a folder or a repository, and which plugin of its list.
    source: str
    listed: str = ""
    # Empty for a folder on this computer, which is used where it is.
    commit: str = ""
    ref: str = ""
    enabled: bool = True
    # What a marketplace says about a plugin, which may have no manifest of its own.
    entry: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PluginLanguageServer:
    """A program that finds errors in files, as a plugin describes it. Paths of the plugin are filled in."""

    name: str
    command: str
    # File ending -> the language id the protocol wants.
    languages: Mapping[str, str]
    args: tuple[str, ...] = ()
    env: Mapping[str, str] = field(default_factory=dict)
    options: Mapping[str, Any] = field(default_factory=dict)
    settings: Mapping[str, Any] = field(default_factory=dict)
    # The folder to start it for, when that is not the project.
    folder: str = ""
    start_seconds: float | None = None
    # The plugin's own folders, which the sandbox has to show it.
    readable: tuple[Path, ...] = ()


@dataclass(frozen=True)
class PluginContents:
    """What is in a plugin's folder now."""

    name: str
    version: str = ""
    description: str = ""
    skills: tuple[SkillDefinition, ...] = ()
    agents: tuple[AgentEntry, ...] = ()
    # In the form of ``mcp.json``, by the name a session gives them.
    mcp_servers: Mapping[str, Any] = field(default_factory=dict)
    language_servers: tuple[PluginLanguageServer, ...] = ()
    # Hooks in Wright's own format, or in the one of Claude Code.
    hooks_file: Path | None = None
    claude_hooks: tuple[ClaudeHook, ...] = ()
    # Hooks that cannot run here, and why.
    unsupported_hooks: tuple[str, ...] = ()
    # Parts that cannot be used, in words for the person.
    problems: tuple[str, ...] = ()

    @property
    def is_empty(self) -> bool:
        return not (self.skills or self.agents or self.mcp_servers or self.language_servers or self.hooks_file or self.claude_hooks)


__all__ = [
    "DATA_VARIABLES",
    "MAX_PLUGIN_NAME_CHARS",
    "PLUGIN_NAME_RE",
    "ROOT_VARIABLES",
    "InstalledPlugin",
    "PluginChoiceError",
    "PluginContents",
    "PluginError",
    "PluginLanguageServer",
]
