"""Read a plugin's folder.

Files written for Claude Code and Codex are read as well. Their skills and subagents are
less strict than Wright's own: names and descriptions may be missing, long or
not quite YAML, and tools have other names. What can be understood is used; the
rest is reported and leaves the other parts of the plugin alone.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from ...common.errors import coded
from ...core.variables import expand
from ...domain.model.agent.definition import (
    MAX_AGENT_DESCRIPTION_CHARS,
    MAX_AGENT_FILE_BYTES,
    MAX_AGENT_INSTRUCTIONS_CHARS,
    MAX_AGENTS_PER_DIRECTORY,
    AgentDefinition,
    AgentEntry,
)
from ...domain.model.claude_hooks import ClaudeHook, read_claude_hooks
from ...domain.model.lifecycle import HOOKABLE_EVENT_NAMES
from ...domain.model.mcp import mcp_entry_problem
from ...domain.model.plugin import (
    DATA_VARIABLES,
    MAX_PLUGIN_NAME_CHARS,
    PLUGIN_NAME_RE,
    ROOT_VARIABLES,
    PluginContents,
    PluginError,
    PluginLanguageServer,
)
from ...domain.model.skills import (
    MAX_SKILL_BODY_CHARS,
    MAX_SKILL_DESCRIPTION_CHARS,
    MAX_SKILL_FILE_BYTES,
    MAX_SKILLS,
    SAFE_SKILL_ID_RE,
    SkillDefinition,
    SkillMeta,
)
from ...domain.model.tool_names import BUILTIN_TOOL_NAMES, canonical_tool_name
from .frontmatter import FrontmatterError, parse_frontmatter

MANIFESTS = (".wright-plugin/plugin.json", ".claude-plugin/plugin.json", ".codex-plugin/plugin.json")
MARKETPLACES = (".wright-plugin/marketplace.json", ".claude-plugin/marketplace.json", ".agents/plugins/marketplace.json")
# The files a plugin is read from; its programs and pictures are not among them.
READ_FROM = ("*.md", "*.json")
# Room for a list of thousands of plugins.
_MAX_JSON_BYTES = 10_000_000

_TOOLS = {
    "Agent": "spawn_agent", "AskUserQuestion": "ask_user", "Bash": "shell", "BashOutput": "shell_output", "Edit": "edit",
    "Glob": "glob", "Grep": "grep", "KillShell": "shell_kill", "LS": "glob", "LSP": "code_lookup", "MultiEdit": "edit", "NotebookEdit": "notebook_edit", "Read": "read",
    "Skill": "load_skill", "Task": "spawn_agent", "TodoWrite": "update_plan", "WebFetch": "web_fetch",
    "WebSearch": "web_search", "Write": "write",
}
# A subagent never has these, whatever its file says.
_NOT_FOR_SUBAGENTS = frozenset({"ask_user", "load_skill", "shell_kill", "shell_output", "spawn_agent"})
# Settings of Claude Code that take nothing away when they are left out.
_AGENT_KEYS = frozenset({
    "name", "description", "tools", "model", "background", "color", "effort", "hooks", "initialPrompt", "isolation",
    "maxTurns", "mcpServers", "memory", "omitClaudeMd", "permissionMode", "skills",
})


# Parts of Claude Code plugins that Wright has nothing for: the manifest's key, the usual place, and what they are.
_UNUSED_PARTS = (
    ("outputStyles", "output-styles", "output styles"), ("themes", "themes", "themes"), ("monitors", "monitors", "monitors"),
    ("channels", None, "channels"), ("apps", None, "ChatGPT connectors (apps)"),
    ("userConfig", None, "questions about settings (userConfig)"),
)


def read_json(path: Path) -> dict[str, Any]:
    try:
        if path.stat().st_size > _MAX_JSON_BYTES:
            raise PluginError(f"{path} is too large")
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        if isinstance(exc, PluginError):
            raise
        raise PluginError(f"{path} cannot be read: {exc}") from exc
    if not isinstance(value, dict):
        raise PluginError(f"{path} must hold a JSON object")
    return value


def find_file(root: Path, names: tuple[str, ...]) -> Path | None:
    return next((root / name for name in names if (root / name).is_file()), None)


def read_manifest(root: Path, entry: Mapping[str, Any]) -> dict[str, Any]:
    """The plugin's own manifest over what its marketplace says about it."""
    path = find_file(root, MANIFESTS)
    manifest = {**entry, **(read_json(path) if path is not None else {})}
    name = manifest.get("name")
    if path is None and not entry:
        raise coded(PluginError(f"{root} is not a plugin: it has no {MANIFESTS[1]}"), "error.plugin_none", file=MANIFESTS[1])
    if not isinstance(name, str) or len(name) > MAX_PLUGIN_NAME_CHARS or PLUGIN_NAME_RE.fullmatch(name) is None:
        raise PluginError(f"the plugin's name {name!r} must be lowercase letters and digits, joined by hyphens")
    return manifest


def read_plugin(root: Path, entry: Mapping[str, Any], data: Path) -> PluginContents:
    manifest = read_manifest(root, entry)
    reader = _Reader(root, manifest, data)
    skills = tuple(reader.skills())
    hooks_file, claude_hooks, unsupported_hooks = reader.read_hooks()
    return PluginContents(
        name=manifest["name"], version=_text(manifest.get("version"), 100), description=_text(manifest.get("description"), 500),
        skills=skills, agents=tuple(reader.agents()), mcp_servers=reader.mcp_servers(),
        language_servers=tuple(reader.language_servers()), hooks_file=hooks_file,
        claude_hooks=claude_hooks, unsupported_hooks=unsupported_hooks, problems=(*reader.problems, *reader.unused_parts()),
    )


def read_agent_files(root: Path, project: Path) -> tuple[list[SkillDefinition], list[AgentEntry], list[str]]:
    """The skills, commands and subagents of a folder such as ``.claude``, under their plain names, and the problems.

    Such a folder may link to another one of the ``project``.
    """
    reader = _Reader(root, {"name": ""}, root, within=project)
    return reader.skills(), reader.agents(), reader.problems


def plugin_variables(root: Path, data: Path) -> dict[str, str]:
    """What a plugin's programs find in their environment."""
    return {**dict.fromkeys(ROOT_VARIABLES, str(root)), **dict.fromkeys(DATA_VARIABLES, str(data))}


class _Reader:
    def __init__(self, root: Path, manifest: Mapping[str, Any], data: Path, within: Path | None = None) -> None:
        self.within = (within or root).resolve()
        self.root, self.manifest, self.name = root, manifest, str(manifest["name"])
        self.data, self.variables = data, plugin_variables(root, data)
        self.problems: list[str] = []

    def _places(self, key: str) -> Iterator[Path]:
        """The usual folder of one kind of file, and the further places the manifest names."""
        named = self.manifest.get(key)
        named = [named] if isinstance(named, str) else named if isinstance(named, list) else []
        named = [item for item in named if isinstance(item, str)]
        # Several plugins of one list can share a folder; then the list says which files are whose.
        usual = [] if named and find_file(self.root, MANIFESTS) is None else [key]
        for place in dict.fromkeys([*usual, *named]):
            path = (self.root / place).resolve()
            if not path.is_relative_to(self.within):
                self.problems.append(f"{key}: {place} is outside the plugin")
            elif path.exists():
                yield path
            elif place != key:
                self.problems.append(f"{key}: {place} is missing")

    def _full_name(self, name: str) -> str:
        return f"{self.name}:{name}" if self.name else name

    def _markdown(self, path: Path, limit: int) -> tuple[dict[str, Any], str]:
        if path.is_symlink() or not path.resolve().is_relative_to(self.within):
            raise PluginError("links are not followed")
        if path.stat().st_size > limit:
            raise PluginError("the file is too large")
        text = path.read_text(encoding="utf-8")
        for name in (*ROOT_VARIABLES, *DATA_VARIABLES):
            text = text.replace(f"${{{name}}}", self.variables[name])
        return lenient_frontmatter(text)

    def unused_parts(self) -> Iterator[str]:
        for key, folder, what in _UNUSED_PARTS:
            if self.manifest.get(key) or (folder and (self.root / folder).is_dir()):
                yield f"{what}: Wright does not have these"

    # Skills

    def skills(self) -> list[SkillDefinition]:
        found: dict[str, SkillDefinition] = {}
        for path, name in [*self._skill_files(), *self._command_files()]:
            if len(found) >= MAX_SKILLS:
                self.problems.append(f"only the first {MAX_SKILLS} skills are used")
                break
            try:
                definition = self._skill(path, name)
            except (PluginError, OSError, UnicodeDecodeError) as exc:
                self.problems.append(f"skill {name}: {exc}")
                continue
            found.setdefault(definition.id, definition)
        return list(found.values())

    def _skill_files(self) -> Iterator[tuple[Path, str]]:
        for place in self._places("skills"):
            if (place / "SKILL.md").is_file():
                yield place / "SKILL.md", self.name if place == self.root.resolve() else place.name
                continue
            for folder in _children(place):
                if (folder / "SKILL.md").is_file():
                    yield folder / "SKILL.md", folder.name

    def _command_files(self) -> Iterator[tuple[Path, str]]:
        for place in self._places("commands"):
            files = [place] if place.is_file() else sorted(place.rglob("*.md"))
            for path in files:
                if path.suffix == ".md" and path.name.lower() != "readme.md":
                    yield path, path.stem

    def _skill(self, path: Path, name: str) -> SkillDefinition:
        name = name.lower().replace("_", "-").replace(" ", "-")
        if SAFE_SKILL_ID_RE.fullmatch(name) is None or len(name) > 64:
            raise PluginError("the name must be letters and digits, joined by hyphens")
        meta, body = self._markdown(path, MAX_SKILL_FILE_BYTES)
        body = body.strip()
        if not body or len(body) > MAX_SKILL_BODY_CHARS:
            raise PluginError("the text is empty" if not body else "the text is too long")
        if re.search(r"\$(?:ARGUMENTS|[1-9])", body):
            body = (
                "[In this text $ARGUMENTS stands for everything the person wrote after the command, "
                f"and $1, $2 and so on for its words.]\n\n{body}"
            )
        if "!`" in body:
            body = f"[Where this text has !`command`, run that command and read its output there.]\n\n{body}"
        description = _text(meta.get("description"), MAX_SKILL_DESCRIPTION_CHARS) or _text(body.lstrip("#[ ").splitlines()[0], 200)
        identifier = self._full_name(name)
        return SkillDefinition(SkillMeta(
            id=identifier, name=identifier, description=description, allowed_tools=tuple(_tools(meta.get("allowed-tools"))), path=path,
        ), body)

    # Subagents

    def agents(self) -> list[AgentEntry]:
        found: dict[str, AgentEntry] = {}
        for place in self._places("agents"):
            for path in [place] if place.is_file() else sorted(place.glob("*.md")):
                if path.suffix != ".md" or path.name.lower() == "readme.md" or len(found) >= MAX_AGENTS_PER_DIRECTORY:
                    continue
                name = self._full_name(path.stem.lower())
                try:
                    entry = AgentEntry(name, path, self._agent(name, path))
                except (PluginError, OSError, UnicodeDecodeError) as exc:
                    self.problems.append(f"subagent {path.stem}: {exc}")
                    entry = AgentEntry(name, path, error=str(exc))
                found.setdefault(name, entry)
        return list(found.values())

    def _agent(self, name: str, path: Path) -> AgentDefinition:
        meta, body = self._markdown(path, MAX_AGENT_FILE_BYTES)
        # Something like "disallowedTools" says the subagent must have less than it would get.
        if unknown := sorted(str(key) for key in meta if key not in _AGENT_KEYS):
            raise PluginError(f"it uses what Wright does not know: {', '.join(unknown)}")
        if not body.strip() or len(body) > MAX_AGENT_INSTRUCTIONS_CHARS:
            raise PluginError("its instructions are missing or too long")
        tools = None
        if meta.get("tools") not in (None, "", "*"):
            # Every tool it asks for that Wright does not have only makes it smaller.
            tools = tuple(tool for tool in _tools(meta["tools"]) if tool not in _NOT_FOR_SUBAGENTS)
            if not tools:
                raise PluginError("Wright has none of its tools")
        model = _text(meta.get("model"), 200)
        return AgentDefinition(
            name=name, description=_text(meta.get("description"), MAX_AGENT_DESCRIPTION_CHARS) or name, instructions=body.strip(),
            path=path, tools=tools, tools_optional=True, model=model if "/" in model else "",  # "sonnet" and the like name no model here
        )

    # Programs

    def mcp_servers(self) -> dict[str, Any]:
        servers = self._servers("mcpServers", ".mcp.json", "MCP servers")
        ready: dict[str, Any] = {}
        for name, entry in servers.items():
            if isinstance(entry, dict):
                entry = expand(entry, {**os.environ, **self.variables})
                if entry.get("command"):
                    entry = {**entry, "env": {**self.variables, **(entry.get("env") or {})}}
            if problem := mcp_entry_problem(entry):
                self.problems.append(f"MCP server {name}: {problem}")
            title = re.sub(r"[^A-Za-z0-9_-]", "-", self.name if name == self.name else f"{self.name}-{name}")
            ready[title] = entry
        return ready

    def language_servers(self) -> Iterator[PluginLanguageServer]:
        for name, entry in self._servers("lspServers", ".lsp.json", "language servers").items():
            try:
                server = _language_server(name, expand(entry, self.variables))
            except PluginError as exc:
                self.problems.append(f"language server {name}: {exc}")
                continue
            yield replace(server, env={**self.variables, **server.env}, readable=(self.root, self.data))

    def _servers(self, key: str, usual: str, what: str) -> dict[str, Any]:
        """The servers of one kind from their usual file and from the manifest; the later of a name wins."""
        servers: dict[str, Any] = {}
        named = self.manifest.get(key)
        for source in [usual, *(named if isinstance(named, list) else [named] if named else [])]:
            try:
                servers.update(self._servers_in(source, key, optional=source == usual))
            except PluginError as exc:
                self.problems.append(f"{what}: {exc}")
        return servers

    def _servers_in(self, source: Any, key: str, *, optional: bool) -> dict[str, Any]:
        if isinstance(source, str):
            path = (self.root / source).resolve()
            if not path.is_relative_to(self.root.resolve()):
                raise PluginError(f"{source} is outside the plugin")
            if optional and not path.is_file():
                return {}
            source = read_json(path)
        if not isinstance(source, dict):
            raise PluginError("must be an object or the name of a file")
        servers = source.get(key, source)
        if not isinstance(servers, dict):
            raise PluginError(f"{key} must be an object")
        return servers

    def read_hooks(self) -> tuple[Path | None, tuple[ClaudeHook, ...], tuple[str, ...]]:
        """A file in Wright's format, or the hooks of Claude Code and which of them cannot run."""
        named = self.manifest.get("hooks")
        sources = ["hooks/hooks.json", *(named if isinstance(named, list) else [named] if named else [])]
        hooks: list[ClaudeHook] = []
        unsupported: list[str] = []
        read: set[Path] = set()
        for source in sources:
            try:
                events = source
                if isinstance(source, str):
                    path = (self.root / source).resolve()
                    if not path.is_relative_to(self.root.resolve()):
                        raise PluginError(f"{source} is outside the plugin")
                    if path in read or (source == sources[0] and not path.is_file()):
                        continue
                    read.add(path)
                    events = read_json(path).get("hooks")
                    if isinstance(events, dict) and set(events) & HOOKABLE_EVENT_NAMES:
                        return path, (), ()
                elif isinstance(source, dict):
                    events = source.get("hooks", source)
                found, left_out = read_claude_hooks(events)
            except PluginError as exc:
                self.problems.append(f"hooks: {exc}")
                continue
            hooks.extend(found)
            unsupported.extend(left_out)
        return None, tuple(hooks), tuple(dict.fromkeys(unsupported))


def _language_server(name: str, entry: Any) -> PluginLanguageServer:
    if not isinstance(entry, dict):
        raise PluginError("must be an object")
    command = entry.get("command")
    if not isinstance(command, str) or not command.strip():
        raise PluginError("it has no command")
    if not Path(command).is_absolute() and re.search(r"[\s/\\]", command):
        raise PluginError("its command must be the name of a program or a full path, with the arguments in args")
    if entry.get("diagnostics") is False:
        raise PluginError("it is not meant to report errors, and Wright uses it for nothing else")
    if "${user_config." in json.dumps(entry):
        raise PluginError("it needs values from user_config, which Wright does not ask for")
    parts = {key: entry.get(key) or {} for key in ("extensionToLanguage", "env", "initializationOptions", "settings")}
    args = entry.get("args") or []
    if not all(isinstance(part, dict) for part in parts.values()) or not isinstance(args, list):
        raise PluginError("one of its fields has the wrong form")
    languages = {str(ending): str(language) for ending, language in parts["extensionToLanguage"].items()}
    if not languages or not all(ending.startswith(".") for ending in languages):
        raise PluginError("extensionToLanguage must name file endings such as .go")
    if not all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) for key in parts["env"]):
        raise PluginError("env has a name that no variable can have")
    seconds = entry.get("startupTimeout")
    return PluginLanguageServer(
        name=name, command=command, languages=languages, args=tuple(map(str, args)),
        env={key: str(value) for key, value in parts["env"].items()}, options=parts["initializationOptions"],
        settings=parts["settings"], folder=str(entry.get("workspaceFolder") or ""),
        start_seconds=seconds / 1000 if isinstance(seconds, (int, float)) and seconds > 0 else None,
    )


def lenient_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """The fields above a Markdown text, if it has any.

    Descriptions often hold a colon or an example without quotes, which YAML
    refuses. Then each line that starts with a name gives one field.
    """
    text = text.removeprefix("\ufeff")
    if not text.startswith("---"):
        return {}, text
    try:
        return parse_frontmatter(text)
    except FrontmatterError as exc:
        parts = re.split(r"^---[ \t]*\r?$", text, maxsplit=2, flags=re.MULTILINE)
        if len(parts) < 3:
            raise PluginError(str(exc)) from exc
    fields: dict[str, Any] = {}
    last = ""
    for line in parts[1].splitlines():
        if found := re.match(r"([A-Za-z][\w-]*):(?:\s+(.*))?$", line):
            last = found[1]
            fields[last] = (found[2] or "").strip().strip("\"'")
        elif last and line.strip():
            fields[last] = f"{fields[last]} {line.strip()}".strip()
    return fields, parts[2]


def _tools(value: Any) -> list[str]:
    """Wright's names for the tools of a list; ``Bash(git *)`` counts as the tool. Unknown ones are left out."""
    if isinstance(value, str):
        value = re.split(r"[,\s]+(?![^()]*\))", value.strip().strip("[]"))
    names = (str(item).strip().strip("\"'").partition("(")[0] for item in value or () if item)
    known = (_TOOLS.get(name) or canonical_tool_name(name) for name in names)
    return list(dict.fromkeys(name for name in known if name in BUILTIN_TOOL_NAMES or name.startswith("mcp__")))


def _text(value: Any, limit: int) -> str:
    text = " ".join(value.split()) if isinstance(value, str) else ""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _children(folder: Path) -> list[Path]:
    try:
        return sorted(path for path in folder.iterdir() if path.is_dir() and not path.is_symlink())
    except OSError:
        return []


__all__ = ["MARKETPLACES", "READ_FROM", "expand", "find_file", "lenient_frontmatter", "plugin_variables", "read_agent_files", "read_json", "read_manifest", "read_plugin"]
