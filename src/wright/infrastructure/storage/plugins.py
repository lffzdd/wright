"""Install plugins under Wright's home and give sessions what they contain.

``plugins/installed.json`` lists them. One from a repository is a copy under
``plugins/content``; a folder on this computer is used where it is, so whoever
writes a plugin sees every change in the next session.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import threading
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from ...common.errors import coded
from ...core.logger import get_logger
from ...core.paths import wright_home
from ...core.remove_tree import remove_tree
from ...core.true_paths import resolved
from ...domain.model.agent.definition import AgentEntry
from ...domain.model.plugin import (
    InstalledPlugin,
    PluginChoiceError,
    PluginContents,
    PluginError,
    PluginLanguageServer,
)
from ...domain.model.publication import PublicationError
from ...domain.model.skills import SkillDefinition
from ..config.plugin_list import (
    PluginListChange,
    installed_plugins,
    plugin_row,
    plugins_dir,
)
from ..publishing.process import readable, run
from .plugin_files import (
    MARKETPLACES,
    find_file,
    read_json,
    read_manifest,
    read_plugin,
)

logger = get_logger(__name__)
_GIT_SECONDS = 300


def plugin_data_dir(name: str) -> Path:
    """Where a plugin's programs keep what must survive an update."""
    return wright_home() / "plugin-data" / name


@dataclass(frozen=True)
class Candidate:
    """A plugin that was fetched and read, and is not installed yet."""

    plugin: InstalledPlugin
    contents: PluginContents
    # The temporary copy; None for a folder that is used in place.
    fetched: Path | None = None


class PluginStore:
    def installed(self) -> list[InstalledPlugin]:
        return installed_plugins()

    def get(self, name: str) -> InstalledPlugin:
        found = next((item for item in self.installed() if item.name == name), None)
        if found is None:
            raise PluginError(f"no plugin {name!r} is installed")
        return found

    def contents(self, plugin: InstalledPlugin) -> PluginContents:
        return read_plugin(plugin.root, plugin.entry, plugin_data_dir(plugin.name))

    def set_enabled(self, name: str, enabled: bool) -> None:
        with PluginListChange() as rows:
            if name not in rows:
                raise PluginError(f"no plugin {name!r} is installed")
            rows[name]["enabled"] = enabled

    def remove(self, name: str) -> InstalledPlugin:
        """Forget a plugin. A folder that was used in place stays; so does what its programs stored."""
        plugin = self.get(name)
        with PluginListChange() as rows:
            rows.pop(name, None)
        if plugin.commit:
            remove_tree(plugin.root)
        return plugin

    # Installing

    def fetch(self, source: str, name: str = "", ref: str = "") -> Candidate:
        """Get a plugin and read it. Nothing is installed or run."""
        source = source.strip()
        folder = Path(source).expanduser()
        if not folder.is_dir():
            found = self._clone(source, name, ref, "", {})
        elif ref:
            raise PluginError("a folder on this computer has no --ref")
        else:
            source = str(resolved(folder))
            root, entry, elsewhere = _choose(resolved(folder), name)
            if elsewhere is None:
                contents = read_plugin(root, entry, plugin_data_dir("new"))
                found = self._candidate(InstalledPlugin(contents.name, root, source, entry=entry), contents)
            else:
                found = self._clone(elsewhere[0], "", elsewhere[1], elsewhere[2], entry)
        # An update starts from the same place, so it also sees what a list says anew.
        return replace(found, plugin=replace(found.plugin, source=source, listed=name, ref=ref))

    def fetch_update(self, plugin: InstalledPlugin) -> Candidate:
        if not plugin.commit:
            raise coded(PluginError(f"{plugin.name} is a folder on this computer and is always current"), "error.plugin_folder", name=plugin.name)
        found = self.fetch(plugin.source, plugin.listed, plugin.ref)
        if found.plugin.name != plugin.name:
            self.discard(found)
            raise PluginError(f"{plugin.source} now holds a plugin with another name: {found.plugin.name}")
        return replace(found, plugin=replace(found.plugin, enabled=plugin.enabled))

    def install(self, candidate: Candidate) -> InstalledPlugin:
        plugin = candidate.plugin
        with PluginListChange() as rows:
            if candidate.fetched is not None:
                target = plugins_dir() / "content" / plugin.name
                target.parent.mkdir(parents=True, exist_ok=True)
                old = candidate.fetched / "old"
                if target.exists():
                    os.replace(target, old)
                os.replace(plugin.root, target)
                plugin = replace(plugin, root=target)
            rows[plugin.name] = plugin_row(plugin)
            plugin_data_dir(plugin.name).mkdir(parents=True, exist_ok=True)
        self.discard(candidate)
        return plugin

    def discard(self, candidate: Candidate) -> None:
        if candidate.fetched is not None:
            remove_tree(candidate.fetched)

    def _candidate(self, plugin: InstalledPlugin, contents: PluginContents, fetched: Path | None = None) -> Candidate:
        if contents.is_empty:
            reason = "; ".join(contents.problems) or (
                "none of its hooks can run in Wright" if contents.unsupported_hooks else "it has no skills, subagents, MCP servers, language servers or hooks"
            )
            raise coded(PluginError(f"nothing in {plugin.name} can be used: {reason}"), "error.plugin_empty", name=plugin.name, reason=reason)
        return Candidate(plugin, contents, fetched)

    def _clone(self, source: str, name: str, ref: str, subdir: str, entry: Mapping[str, Any]) -> Candidate:
        url = repository_url(source)
        plugins_dir().mkdir(parents=True, exist_ok=True)
        # Beside its later place, so that moving it there is one step.
        work = Path(tempfile.mkdtemp(prefix=".fetch-", dir=plugins_dir()))
        try:
            checkout = work / "repository"
            commit = _download(url, ref, checkout)
            root = resolved(checkout / subdir)
            if not root.is_relative_to(resolved(checkout)) or not root.is_dir():
                raise PluginError(f"{source} has no folder {subdir}")
            if not subdir:
                root, entry, elsewhere = _choose(root, name)
                if elsewhere is not None:
                    remove_tree(work)
                    return self._clone(elsewhere[0], "", elsewhere[1], elsewhere[2], entry)
            contents = read_plugin(root, entry, plugin_data_dir("new"))
            remove_tree(checkout / ".git")
            plugin = InstalledPlugin(contents.name, root, source, commit=commit, entry=entry)
            return self._candidate(plugin, contents, work)
        except BaseException:
            remove_tree(work)
            raise


def _choose(root: Path, name: str) -> tuple[Path, dict[str, Any], tuple[str, str, str] | None]:
    """``(folder, marketplace entry, another repository)`` of the wanted plugin.

    A repository is a plugin itself, or it lists plugins, some of them in other repositories.
    """
    listing = find_file(root, MARKETPLACES)
    if listing is None:
        manifest = read_manifest(root, {})
        if name and name != manifest["name"]:
            raise PluginError(f"this is the plugin {manifest['name']}, not {name}")
        return root, {}, None
    market = read_json(listing)
    entries = {str(item["name"]): item for item in market.get("plugins") or () if isinstance(item, dict) and item.get("name")}
    if not name and len(entries) == 1:
        name = next(iter(entries))
    if name not in entries:
        what = f"there is no plugin {name!r} here" if name else "this is a list of plugins"
        names = tuple(sorted(entries))
        raise PluginChoiceError(f"{what}; add one of these names: {', '.join(names) or 'none'}", names)
    entry = dict(entries[name])
    source = entry.pop("source", "./")
    if isinstance(source, dict):
        kind, url = source.get("source"), str(source.get("url") or source.get("repo") or "")
        if kind not in {"github", "url", "git", "git-subdir"} or not url:
            raise PluginError(f"{name} comes from {kind!r}, which Wright cannot install from")
        return root, entry, (url, str(source.get("sha") or source.get("ref") or ""), str(source.get("path") or ""))
    base = (market.get("metadata") or {}).get("pluginRoot") or ""
    folder = resolved(root / (source if source.startswith("./") or not base else f"{base}/{source}"))
    if not folder.is_relative_to(root) or not folder.is_dir():
        raise PluginError(f"the folder of {name} is missing: {source}")
    return folder, entry, None


def repository_url(source: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9][\w.-]*/[A-Za-z0-9_.][\w.-]*", source):
        return f"https://github.com/{source}"
    if re.match(r"(?:https|ssh|file)://[^-\s]", source) or re.match(r"[\w.-]+@[\w.-]+:[^-\s]", source):
        return source
    raise coded(PluginError(
        f"{source!r} is neither a folder nor a repository. Write OWNER/REPO, an https:// address or a folder"
    ), "error.plugin_source", source=source)


def _download(url: str, ref: str, target: Path) -> str:
    """One commit of a repository, without its history. Returns the commit."""
    git = shutil.which("git")
    if git is None:
        raise coded(PluginError("git is not installed"), "error.plugin_git")
    if ref.startswith("-"):
        raise PluginError(f"{ref!r} is not a branch, tag or commit")
    environment = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1"}
    target.mkdir()

    def call(*arguments: str) -> str:
        try:
            done = run([git, "-c", "core.hooksPath=/dev/null", *arguments], env=environment, cwd=target, timeout=_GIT_SECONDS)
        except PublicationError as exc:
            raise PluginError(str(exc)) from exc
        if done.code:
            reason = readable(done.err, environment, 500)
            raise coded(PluginError(f"{url} could not be downloaded: {reason}"), "error.plugin_download", source=url, reason=reason)
        return done.out.strip()

    call("init", "--quiet")
    call("fetch", "--quiet", "--depth", "1", url, ref or "HEAD")
    call("checkout", "--quiet", "FETCH_HEAD")
    return call("rev-parse", "HEAD")


class PluginLibrary:
    """What the enabled plugins contain, read again when a file of one changes."""

    def __init__(self, store: PluginStore | None = None) -> None:
        self._store = store or PluginStore()
        self._lock = threading.RLock()
        self._stamp: object = None
        self._found: list[tuple[InstalledPlugin, PluginContents]] = []

    def loaded(self) -> list[tuple[InstalledPlugin, PluginContents]]:
        with self._lock:
            stamp = self.stamp()
            if stamp != self._stamp:
                self._found = []
                for plugin in self._store.installed():
                    if not plugin.enabled:
                        continue
                    try:
                        contents = self._store.contents(plugin)
                    except PluginError as exc:
                        logger.warning("plugin %s cannot be used: %s", plugin.name, exc)
                        continue
                    self._found.append((plugin, contents))
                    # Told when it was installed, by ``wright plugin list`` and by ``--doctor``.
                    for problem in contents.problems:
                        logger.info("plugin %s: %s", plugin.name, problem)
                self._stamp = stamp
            return self._found

    def stamp(self) -> tuple:
        """Changes when a plugin is installed, switched or edited."""
        rows: list[tuple] = []
        for plugin in self._store.installed():
            rows.append((plugin.name, plugin.enabled, plugin.commit, str(plugin.root)))
            if plugin.enabled:
                rows.extend(file_stamps(plugin.root))
        return tuple(rows)

    def skills(self) -> list[SkillDefinition]:
        return [skill for _, contents in self.loaded() for skill in contents.skills]

    def agents(self) -> list[AgentEntry]:
        return [entry for _, contents in self.loaded() for entry in contents.agents]

    def mcp_servers(self) -> dict[str, Any]:
        servers: dict[str, Any] = {}
        for _, contents in self.loaded():
            servers.update(contents.mcp_servers)
        return servers

    def language_servers(self) -> list[tuple[str, PluginLanguageServer]]:
        """With the names of their plugins."""
        return [(plugin.name, server) for plugin, contents in self.loaded() for server in contents.language_servers]

    def hooks(self) -> list[tuple[InstalledPlugin, PluginContents]]:
        return [(plugin, contents) for plugin, contents in self.loaded() if contents.hooks_file is not None or contents.claude_hooks]


def file_stamps(root: Path) -> list[tuple]:
    """Times and sizes of the Markdown and JSON files a plugin is read from."""
    rows = []
    for folder, names, files in os.walk(root):
        depth = len(Path(folder).relative_to(root).parts)
        names[:] = sorted(name for name in names if name not in {".git", "node_modules", ".venv"}) if depth < 4 else []
        for name in sorted(files):
            if name.endswith((".md", ".json")):
                try:
                    info = os.stat(os.path.join(folder, name))
                except OSError:
                    continue
                rows.append((os.path.join(folder, name), info.st_mtime_ns, info.st_size))
    return rows


__all__ = ["Candidate", "PluginLibrary", "PluginStore", "file_stamps", "plugin_data_dir", "repository_url"]
