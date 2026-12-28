"""Checks behind ``wright --doctor``: is this installation ready to work, and if not, why.

Everything here only reads: no model is called and no server is contacted.
"""

from __future__ import annotations

import os
import platform
import shutil
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from ... import __version__
from ...core.paths import agent_directories, wright_home
from ...domain.gateway.mcp_config import McpConfigUnreadable
from ...domain.model.mcp import mcp_transport
from ...domain.model.settings import SettingsError
from ...infrastructure.browser import INSTALL_HINT, ExtensionSetup, browser_available
from ...infrastructure.config.mcp_config_store import JsonMcpConfigStore
from ...infrastructure.language.catalog import LANGUAGE_SERVERS, installed_command
from ...infrastructure.runtime.sandbox import sandbox_status
from ...infrastructure.storage.agent_definitions import FileAgentDefinitions
from ...infrastructure.storage.plugins import PluginLibrary
from ...infrastructure.storage.shared_folders import SharedFolders
from ...infrastructure.tools.mcp_client import filled_entry_problem, filled_in_entry
from ...infrastructure.tools.mcp_stdio import program_in
from .plugins import PluginService, plugin_language_servers
from .settings import permission_defaults, settings_service

OK, WARNING, ERROR = "ok", "warning", "error"


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    detail: str


def diagnose(project_root: Path) -> list[Check]:
    """Every check in order; one that breaks is reported and does not hide the others."""
    results: list[Check] = []
    for name, check in _CHECKS.items():
        try:
            results.extend(Check(name, status, detail) for status, detail in check(project_root))
        except Exception as exc:
            results.append(Check(name, ERROR, f"{type(exc).__name__}: {exc}"))
    return results


def _wright(_root: Path) -> Iterator[tuple[str, str]]:
    yield OK, f"{__version__}, Python {platform.python_version()}, {platform.platform()}"


def _data(_root: Path) -> Iterator[tuple[str, str]]:
    home = wright_home()
    existing = next(folder for folder in (home, *home.parents) if folder.exists())
    writable = os.access(existing, os.W_OK | os.X_OK)
    yield (OK, str(home)) if writable else (ERROR, f"{home} is not writable")


def _settings(root: Path) -> Iterator[tuple[str, str]]:
    try:
        warnings = settings_service(root).resolve().warnings
    except SettingsError as exc:
        yield ERROR, str(exc)
        return
    for warning in warnings:
        yield WARNING, str(warning)
    if not warnings:
        yield OK, "no problems in settings.json"


def _permissions(root: Path) -> Iterator[tuple[str, str]]:
    try:
        rules = permission_defaults(root).describe()["rules"]
    except (OSError, ValueError, TypeError) as exc:
        yield ERROR, f"the permission files cannot be used: {exc}"
        return
    without_effect = [rule for rule in rules if rule.get("no_effect")]
    for rule in without_effect:
        meant = f"; did you mean {rule['suggestion']}?" if rule["suggestion"] else ""
        yield WARNING, f"the {rule['effect']} rule {rule['text']} does nothing: no tool has that name{meant}"
    if not without_effect:
        yield OK, "every rule names a tool"


def _models(root: Path) -> Iterator[tuple[str, str]]:
    service = settings_service(root)
    llm = service.load().llm
    models = service.models.overview(llm, service.store.environment())
    if models["config"]["error"]:
        yield ERROR, f"{models['config']['path']}: {models['config']['error']}"
    problems = models["problems"]
    for key, problem in problems.items():
        # Without its own model a session cannot start; the others have a fallback.
        yield ERROR if key == "llm.model" else WARNING, f"{key}: {problem}"
    if not llm.model:
        yield ERROR, "no model is set: choose one in Settings > Models, or start with --model PROVIDER/MODEL"
    elif "llm.model" not in problems:
        yield OK, f"{llm.model} (credential found, not tried)"


def _sandbox(_root: Path) -> Iterator[tuple[str, str]]:
    status = sandbox_status()
    if status["available"]:
        yield OK, status["provider"]
    else:
        yield ERROR, f"{status['provider']}: {status['detail'] or status['state']}"


def _browser(_root: Path) -> Iterator[tuple[str, str]]:
    # Optional, so its absence is nothing to fix.
    if sys.platform == "win32":
        yield OK, "not available on Windows yet"
    elif browser_available():
        yield OK, "Playwright is installed; it uses Chrome, Edge or its own Chromium"
    else:
        yield OK, f"not installed. {INSTALL_HINT}"
        return
    if sys.platform != "win32" and (state := ExtensionSetup().state()).browsers:
        if state.connected:
            yield OK, f"your own browser is connected: {', '.join(state.connected)}"
        else:
            yield WARNING, "your own browser is set up, but Wright's extension is not connected; run: wright browser"


def _programs(_root: Path) -> Iterator[tuple[str, str]]:
    git = shutil.which("git")
    yield (OK, git) if git else (WARNING, "git is missing: no change review, worktrees or undo by commit")
    rg = shutil.which("rg")
    yield (OK, rg) if rg else (WARNING, "ripgrep (rg) is missing: searches are slower")


def _language_servers(root: Path) -> Iterator[tuple[str, str]]:
    found = [f"{server.name}: {command[0]}" for server in (*plugin_language_servers(), *LANGUAGE_SERVERS)
             if (command := installed_command(server, root, root)) is not None]
    # Optional, so their absence is nothing to fix.
    yield OK, ", ".join(found) or "none installed; with one, such as pyright, the model sees which errors an edit causes"


def _mcp(root: Path) -> Iterator[tuple[str, str]]:
    store = JsonMcpConfigStore(root)
    names: set[str] = set()
    for scope in ("user", "project"):
        try:
            servers = store.servers(scope)
        except McpConfigUnreadable as exc:
            yield ERROR, str(exc)
            continue
        names.update(servers)
        for name, entry in servers.items():
            where = f"{store.path(scope)}: mcpServers.{name}"
            entry = filled_in_entry(entry)
            problem = filled_entry_problem(entry)
            if problem is not None:
                yield WARNING, f"{where}: {problem}"
            elif mcp_transport(entry) == "stdio" and entry.get("enabled") is not False:
                command = entry["command"]
                folder = root.resolve() if scope == "project" else None
                if shutil.which(program_in(command, folder), path=(entry.get("env") or {}).get("PATH")) is None:
                    yield WARNING, f"{where}: command not found: {command}"
    yield OK, f"{len(names)} servers configured (not contacted)"


def _agents(root: Path) -> Iterator[tuple[str, str]]:
    shared = SharedFolders(root)
    entries = FileAgentDefinitions(agent_directories(root), PluginLibrary(), shared).entries()
    others = {entry.path for entry in shared.agents()}
    for entry in entries:
        if entry.error and entry.path not in others:
            yield ERROR, f"{entry.path}: {entry.error}"
    # Written for another program, so Wright does without what it cannot use.
    for problem in shared.problems():
        yield WARNING, problem
    names = ", ".join(entry.name for entry in entries if not entry.error)
    yield OK, f"subagents defined: {names or 'none'}"


def _plugins(_root: Path) -> Iterator[tuple[str, str]]:
    rows = PluginService().rows()
    for row in rows:
        for problem in row["problems"]:
            yield WARNING, f"{row['name']}: {problem}"
        for reason in row["unsupported_hooks"]:
            yield WARNING, f"{row['name']}: a hook does not run in Wright: {reason}"
    yield OK, f"plugins installed: {', '.join(row['name'] for row in rows) or 'none'}"


def _project(root: Path) -> Iterator[tuple[str, str]]:
    if not root.is_dir():
        yield ERROR, f"{root} is not a directory"
        return
    yield OK, str(root)
    if not any((folder / ".git").exists() for folder in (root, *root.parents)):
        yield WARNING, "not a Git repository: changes cannot be compared with a commit"


_CHECKS: dict[str, Callable[[Path], Iterator[tuple[str, str]]]] = {
    "wright": _wright, "data": _data, "settings": _settings, "permissions": _permissions, "model": _models,
    "sandbox": _sandbox, "browser": _browser, "programs": _programs,
    "language servers": _language_servers, "mcp": _mcp, "agents": _agents, "plugins": _plugins, "project": _project,
}

__all__ = ["ERROR", "OK", "WARNING", "Check", "diagnose"]
