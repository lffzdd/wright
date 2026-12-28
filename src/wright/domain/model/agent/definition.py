"""A subagent the user or the project defines in a Markdown file.

A definition in a file only narrows: ``tools`` picks from what an ordinary subagent of the
session would get. A work brings the tools of its own blocks. Nothing in it changes permissions or the sandbox.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ..tool_definition import Tool

MAX_AGENT_FILE_BYTES = 128_000
MAX_AGENT_INSTRUCTIONS_CHARS = 20_000
MAX_AGENT_DESCRIPTION_CHARS = 1_024
MAX_AGENT_NAME_CHARS = 64
# Per directory, so a project cannot crowd out the user's own.
MAX_AGENTS_PER_DIRECTORY = 40

AGENT_NAME_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


class AgentDefinitionError(ValueError):
    """The definition is missing or cannot be used."""


@dataclass(frozen=True)
class AgentDefinition:
    name: str
    description: str
    instructions: str
    path: Path
    # None: every tool an ordinary subagent gets. An empty tuple: none at all.
    tools: tuple[str, ...] | None = None
    # Do without the tools that are not available here, as long as one is left.
    tools_optional: bool = False
    # Empty: the model ordinary subagents use.
    model: str = ""
    # What it gets in place of the tools of the agent that starts it.
    offered: tuple[Tool, ...] | None = None
    # Whether it is told the project's instructions; None: as the agent that starts it.
    project_instructions: bool | None = None


@dataclass(frozen=True)
class AgentEntry:
    """One name found on disk: its definition, or why the file cannot be used."""

    name: str
    path: Path
    definition: AgentDefinition | None = None
    error: str = ""


__all__ = [
    "AGENT_NAME_RE",
    "MAX_AGENTS_PER_DIRECTORY",
    "MAX_AGENT_DESCRIPTION_CHARS",
    "MAX_AGENT_FILE_BYTES",
    "MAX_AGENT_INSTRUCTIONS_CHARS",
    "MAX_AGENT_NAME_CHARS",
    "AgentDefinition",
    "AgentDefinitionError",
    "AgentEntry",
]
