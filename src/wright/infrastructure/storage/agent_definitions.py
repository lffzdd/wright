"""Subagent definitions: ``agents/<name>.md`` in the project, also in ``.claude``, and in the user's Wright home."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ...core.logger import get_logger
from ...domain.model.agent.definition import (
    AGENT_NAME_RE,
    MAX_AGENT_DESCRIPTION_CHARS,
    MAX_AGENT_FILE_BYTES,
    MAX_AGENT_INSTRUCTIONS_CHARS,
    MAX_AGENT_NAME_CHARS,
    MAX_AGENTS_PER_DIRECTORY,
    AgentDefinition,
    AgentDefinitionError,
    AgentEntry,
)
from ...domain.model.tool_names import canonical_tool_name
from .frontmatter import FrontmatterError, parse_frontmatter
from .plugins import PluginLibrary
from .shared_folders import SharedFolders

logger = get_logger(__name__)

_KEYS = ("name", "description", "tools", "model")


def _valid_name(name: str) -> bool:
    return len(name) <= MAX_AGENT_NAME_CHARS and AGENT_NAME_RE.fullmatch(name) is not None


def _one_line(frontmatter: dict[str, Any], field: str, limit: int) -> str:
    value = frontmatter.get(field)
    if not isinstance(value, str) or not value.strip():
        raise AgentDefinitionError(f"{field} must be a non-empty string")
    text = " ".join(value.split())
    if len(text) > limit:
        raise AgentDefinitionError(f"{field} must not exceed {limit} characters (got {len(text)})")
    return text


def _tools(frontmatter: dict[str, Any]) -> tuple[str, ...] | None:
    if "tools" not in frontmatter:
        return None
    value = frontmatter["tools"]
    if isinstance(value, str):
        value = value.replace(",", " ").split()
    # An empty value could mean "no tools" or "all of them", so it is refused.
    if value is None or not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
        raise AgentDefinitionError(
            "tools must be a list of tool names; remove the line to allow every subagent tool, or write [] for none"
        )
    return tuple(dict.fromkeys(canonical_tool_name(item.strip()) for item in value))


def parse_agent_markdown(name: str, text: str, path: Path) -> AgentDefinition:
    try:
        frontmatter, body = parse_frontmatter(text)
    except FrontmatterError as exc:
        raise AgentDefinitionError(str(exc)) from exc
    # A misspelled "tools" would otherwise silently allow everything.
    unknown = sorted(str(key) for key in frontmatter if key not in _KEYS)
    if unknown:
        raise AgentDefinitionError(f"unknown fields: {', '.join(unknown)} (allowed: {', '.join(_KEYS)})")
    if _one_line(frontmatter, "name", MAX_AGENT_NAME_CHARS) != name:
        raise AgentDefinitionError(f"name must match the file name: {name}")
    instructions = body.strip()
    if not instructions:
        raise AgentDefinitionError("write the subagent's instructions below the frontmatter")
    if len(instructions) > MAX_AGENT_INSTRUCTIONS_CHARS:
        raise AgentDefinitionError(
            f"instructions must not exceed {MAX_AGENT_INSTRUCTIONS_CHARS} characters (got {len(instructions)})"
        )
    return AgentDefinition(
        name=name,
        description=_one_line(frontmatter, "description", MAX_AGENT_DESCRIPTION_CHARS),
        instructions=instructions,
        path=path,
        tools=_tools(frontmatter),
        model=_one_line(frontmatter, "model", 200) if "model" in frontmatter else "",
    )


def load_agent_file(path: Path) -> AgentDefinition:
    try:
        if path.is_symlink():
            raise AgentDefinitionError("symbolic links are not followed")
        if not path.is_file():
            raise AgentDefinitionError("not a regular file")
        size = path.stat().st_size
        if size > MAX_AGENT_FILE_BYTES:
            raise AgentDefinitionError(f"the file is too large ({size} bytes, limit {MAX_AGENT_FILE_BYTES})")
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise AgentDefinitionError(f"not valid UTF-8: {exc.reason}") from exc
    except OSError as exc:
        raise AgentDefinitionError(f"cannot read the file: {exc}") from exc
    return parse_agent_markdown(path.stem, text, path)


def _definition(entries: Sequence[AgentEntry], name: str) -> AgentDefinition | None:
    entry = next((item for item in entries if item.name == name), None)
    if entry is not None and entry.definition is None:
        raise AgentDefinitionError(f"{entry.path}: {entry.error}")
    return entry.definition if entry is not None else None


class FileAgentDefinitions:
    """Definitions in several directories; for one name the first directory wins.

    A broken file still claims its name: falling through to another directory's
    definition could run one with more tools than the file meant to allow.
    """

    def __init__(self, directories: Sequence[Path], plugins: PluginLibrary | None = None,
                 shared: SharedFolders | None = None) -> None:
        self._plugins = plugins
        # Next in line after the first directory, the project's own.
        self._shared = shared
        self.directories = tuple(directories)

    def entries(self) -> list[AgentEntry]:
        found: dict[str, AgentEntry] = {}
        for directory in self.directories:
            for entry in self._scan(directory):
                found.setdefault(entry.name, entry)
            if directory == self.directories[0]:
                for entry in self._of_shared():
                    found.setdefault(entry.name, entry)
        found.update((entry.name, entry) for entry in self._of_plugins())
        return sorted(found.values(), key=lambda entry: entry.name)

    def _of_plugins(self) -> list[AgentEntry]:
        return self._plugins.agents() if self._plugins is not None else []

    def _of_shared(self) -> list[AgentEntry]:
        return self._shared.agents() if self._shared is not None else []

    def get(self, name: str) -> AgentDefinition:
        if definition := _definition(self._of_plugins(), name):
            return definition
        for directory in self.directories if _valid_name(name) else ():
            path = directory / f"{name}.md"
            try:
                if path.is_symlink() or path.exists():
                    return load_agent_file(path)
            except (AgentDefinitionError, OSError) as exc:
                raise AgentDefinitionError(f"{path}: {exc}") from exc
            if directory == self.directories[0] and (definition := _definition(self._of_shared(), name)):
                return definition
        known = ", ".join(entry.name for entry in self.entries()) or "none"
        raise AgentDefinitionError(f"no such subagent; defined: {known}")

    def _scan(self, directory: Path) -> list[AgentEntry]:
        try:
            paths = sorted(path for path in directory.iterdir() if path.suffix == ".md")
        except FileNotFoundError:
            return []
        except OSError as exc:
            logger.warning("cannot scan subagents in %s: %s", directory, exc)
            return []
        entries: list[AgentEntry] = []
        for path in paths:
            if not _valid_name(path.stem):
                logger.warning("ignored %s: a subagent's file name is lowercase letters, digits and hyphens", path)
                continue
            if len(entries) >= MAX_AGENTS_PER_DIRECTORY:
                logger.warning("ignored subagents after the first %d in %s", MAX_AGENTS_PER_DIRECTORY, directory)
                break
            try:
                entries.append(AgentEntry(path.stem, path, load_agent_file(path)))
            except AgentDefinitionError as exc:
                logger.warning("subagent %s cannot be used: %s", path, exc)
                entries.append(AgentEntry(path.stem, path, error=str(exc)))
        return entries


__all__ = ["FileAgentDefinitions", "load_agent_file", "parse_agent_markdown"]
