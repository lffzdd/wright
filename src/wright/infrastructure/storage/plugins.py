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
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import quote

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
from ...domain.model.skills import SkillDefinition
from ..config.plugin_list import (
    PluginListChange,
    installed_plugins,
    plugin_row,
    plugins_dir,
)
from .marketplaces import MAX_AGE_SECONDS, Marketplace, MarketplaceStore
from .plugin_download import download, repository_url
from .plugin_files import (
    MARKETPLACES,
    READ_FROM,
    find_file,
    read_json,
    read_manifest,
    read_plugin,
)

logger = get_logger(__name__)
# An update looks at the newest list, but updating ten plugins gets it once.
_UPDATE_LIST_AGE = 60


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
    def __init__(self) -> None:
        self.marketplaces = MarketplaceStore()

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

    def fetch(self, source: str, name: str = "", ref: str = "", list_age: float = MAX_AGE_SECONDS, *, look: bool = False) -> Candidate:
        """Get a plugin and read it. Nothing is installed or run.

        To ``look`` at it gets only the files that say what is in it, so that one cannot be installed.
        """
        source = source.strip()
        folder = Path(source).expanduser()
        if not folder.is_dir():
            market = self.marketplaces.checkout(source, list_age) if name and not ref else None
            found = self._clone(source, name, ref, "", {}, look) if market is None else self._from_marketplace(market, name, look)
        elif ref:
            raise PluginError("a folder on this computer has no --ref")
        else:
            source = str(resolved(folder))
            root, entry, elsewhere = _choose(resolved(folder), name)
            if elsewhere is None:
                contents = read_plugin(root, entry, plugin_data_dir("new"))
                found = self._candidate(InstalledPlugin(contents.name, root, source, entry=entry), contents)
            else:
                found = self._clone(elsewhere[0], "", elsewhere[1], elsewhere[2], entry, look, listed=True)
        # An update starts from the same place, so it also sees what a list says anew.
        return replace(found, plugin=replace(found.plugin, source=source, listed=name, ref=ref))

    def fetch_update(self, plugin: InstalledPlugin) -> Candidate:
        if not plugin.commit:
            raise coded(PluginError(f"{plugin.name} is a folder on this computer and is always current"), "error.plugin_folder", name=plugin.name)
        found = self.fetch(plugin.source, plugin.listed, plugin.ref, _UPDATE_LIST_AGE)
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

    def _from_marketplace(self, market: Marketplace, name: str, look: bool) -> Candidate:
        root, entry, elsewhere = _choose(resolved(market.root), name)
        if elsewhere is not None:
            return self._clone(elsewhere[0], "", elsewhere[1], elsewhere[2], entry, look, listed=True)
        if look:
            contents = read_plugin(root, entry, plugin_data_dir("new"))
            return self._candidate(InstalledPlugin(contents.name, root, market.source, commit=market.commit, entry=entry), contents)
        work = Path(tempfile.mkdtemp(prefix=".fetch-", dir=plugins_dir()))
        try:
            copy = resolved(work) / "repository"
            shutil.copytree(root, copy, symlinks=True)
            contents = read_plugin(copy, entry, plugin_data_dir("new"))
            return self._candidate(InstalledPlugin(contents.name, copy, market.source, commit=market.commit, entry=entry), contents, work)
        except BaseException:
            remove_tree(work)
            raise

    def _clone(self, source: str, name: str, ref: str, subdir: str, entry: Mapping[str, Any], look: bool,
               listed: bool = False) -> Candidate:
        url = repository_url(source)
        plugins_dir().mkdir(parents=True, exist_ok=True)
        # Beside its later place, so that moving it there is one step.
        work = Path(tempfile.mkdtemp(prefix=".fetch-", dir=plugins_dir()))
        try:
            checkout = work / "repository"
            # A list of plugins says in a JSON file where the wanted one is, which may be anywhere.
            prefix = f"/{_inside(subdir)}/**/" if _inside(subdir) else ""
            commit = download(url, ref, checkout, [f"{prefix}{pattern}" for pattern in READ_FROM] if look else ())
            root = resolved(checkout / subdir)
            if not root.is_relative_to(resolved(checkout)) or not root.is_dir():
                raise PluginError(f"{source} has no folder {subdir}")
            # What a list names is the plugin itself, even when that repository has a list too, often of itself.
            if not (subdir or listed):
                root, entry, elsewhere = _choose(root, name)
                if elsewhere is not None:
                    remove_tree(work)
                    return self._clone(elsewhere[0], "", elsewhere[1], elsewhere[2], entry, look, listed=True)
            contents = read_plugin(root, entry, plugin_data_dir("new"))
            remove_tree(checkout / ".git")
            plugin = InstalledPlugin(contents.name, root, source, commit=commit, entry=entry)
            return self._candidate(plugin, contents, work)
        except BaseException:
            remove_tree(work)
            raise


def unknown_origin(source: object) -> str:
    """The kind of place a list says a plugin is in, when Wright cannot get it from there."""
    if not isinstance(source, dict):
        return ""
    kind = source.get("source")
    if not isinstance(kind, str) or not kind:
        return "?"
    return "" if kind == "local" or (kind in {"github", "url", "git", "git-subdir"} and _address(source)) else kind


def _address(source: Mapping[str, Any]) -> str:
    address = source.get("url") or source.get("repo")
    return address if isinstance(address, str) else ""


def folders_in(market: Marketplace, entries: Iterable[Mapping[str, Any]]) -> dict[str, Path]:
    """The folders of the plugins that a list brings along itself, by their names."""
    listing = find_file(market.root, MARKETPLACES)
    if listing is None:
        return {}
    root, base = resolved(market.root), _base_folder(read_json(listing))
    found = {str(entry.get("name")): _folder(root, base, _place(entry.get("source", "./"))) for entry in entries}
    return {name: folder for name, folder in found.items() if folder is not None}


def code_address(market: Marketplace, entry: Mapping[str, Any], folder: Path | None) -> str:
    """Where a person can read a plugin's code, when that is on GitHub."""
    source = entry.get("source")
    if folder is not None:
        repository, commit = market.source, market.commit
        path = folder.relative_to(resolved(market.root)).as_posix()
    elif isinstance(source, dict):
        repository, commit = _address(source), str(source.get("sha") or source.get("ref") or "")
        path = str(source.get("path") or "")
    else:
        return ""
    try:
        url = repository_url(repository).removesuffix("/").removesuffix(".git")
    except PluginError:
        return ""
    if re.fullmatch(r"https://github\.com/[\w.-]+/[\w.-]+", url) is None:
        return ""
    path = quote(_inside(path))
    return f"{url}/tree/{quote(commit or 'HEAD')}{'/' + path if path else ''}" if commit or path else url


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
    source = _place(entry.pop("source", "./"))
    if isinstance(source, dict):
        if kind := unknown_origin(source):
            raise PluginError(f"{name} comes from {kind!r}, which Wright cannot install from")
        return root, entry, (_address(source), str(source.get("sha") or source.get("ref") or ""), str(source.get("path") or ""))
    folder = _folder(root, _base_folder(market), source)
    if folder is None:
        raise PluginError(f"the folder of {name} is missing: {source}")
    return folder, entry, None


def _place(source: Any) -> Any:
    """Codex writes a folder of the list's own repository as ``{"source": "local", "path": …}``."""
    if isinstance(source, dict) and source.get("source") == "local":
        return str(source.get("path") or "./")
    return source


def _base_folder(listing: Mapping[str, Any]) -> str:
    metadata = listing.get("metadata")
    return str(metadata.get("pluginRoot") or "") if isinstance(metadata, dict) else ""


def _folder(root: Path, base: str, source: Any) -> Path | None:
    if not isinstance(source, str):
        return None
    folder = resolved(root / (source if source.startswith("./") or not base else f"{base}/{source}"))
    return folder if folder.is_relative_to(root) and folder.is_dir() else None


def _inside(path: str) -> str:
    """A folder of a repository as Git writes it; empty for the repository itself."""
    path = path.removeprefix("./").strip("/")
    return "" if path == "." else path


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


__all__ = ["Candidate", "PluginLibrary", "PluginStore", "code_address", "file_stamps", "folders_in", "plugin_data_dir", "unknown_origin"]
