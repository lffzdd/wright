"""Plugins for the interfaces: what is installed, and what a new one would bring."""

from __future__ import annotations

import hashlib
import json
import shlex
import shutil
from collections.abc import Collection, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ... import __version__
from ...common.errors import coded, error_display
from ...core.variables import expand
from ...domain.model.lifecycle import LifecycleConfigError
from ...domain.model.mcp import mask_mcp_args
from ...domain.model.plugin import (
    InstalledPlugin,
    PluginChoiceError,
    PluginContents,
    PluginError,
)
from ...infrastructure.config.plugin_list import plugins_dir
from ...infrastructure.language.catalog import (
    LanguageServer,
    cannot_run,
    server_of_plugin,
)
from ...infrastructure.storage.marketplaces import (
    MAX_AGE_SECONDS,
    OFFICIAL_SOURCE,
    Marketplace,
)
from ...infrastructure.storage.plugin_download import same_repository
from ...infrastructure.storage.plugin_files import plugin_variables, read_manifest
from ...infrastructure.storage.plugins import (
    Candidate,
    PluginLibrary,
    PluginStore,
    code_address,
    folders_in,
    plugin_data_dir,
    unknown_origin,
)
from .lifecycle_loader import read_hook_config


@dataclass(frozen=True)
class PluginChange:
    """A plugin that was fetched. ``apply`` installs it, ``cancel`` throws it away."""

    store: PluginStore
    candidate: Candidate
    view: dict[str, Any]
    # Programs it would run outside the sandbox that nobody agreed to yet.
    new_programs: tuple[str, ...]

    def apply(self) -> None:
        self.store.install(self.candidate)

    def cancel(self) -> None:
        self.store.discard(self.candidate)


class PluginService:
    def __init__(self) -> None:
        self._store = PluginStore()

    def rows(self) -> list[dict[str, Any]]:
        return [self._row(plugin) for plugin in self._store.installed()]

    def prepare(self, source: str, name: str = "", ref: str = "") -> PluginChange:
        candidate = self._store.fetch(*self._listed(source, name), ref)
        known = {plugin.name for plugin in self._store.installed()}
        try:
            if candidate.plugin.name in known:
                name = candidate.plugin.name
                raise coded(PluginError(f"{name} is already installed; update it, or remove it first"), "error.plugin_installed", name=name)
            return self._change(candidate, ())
        except BaseException:
            self._store.discard(candidate)
            raise

    def prepare_update(self, name: str) -> PluginChange | None:
        """The newer version of a plugin, or nothing when it is current."""
        plugin = self._store.get(name)
        candidate = self._store.fetch_update(plugin)
        try:
            if candidate.plugin.commit == plugin.commit:
                self._store.discard(candidate)
                return None
            try:
                agreed = programs(plugin, self._store.contents(plugin))
            except PluginError:
                agreed = ()
            return self._change(candidate, agreed)
        except BaseException:
            self._store.discard(candidate)
            raise

    def preview(self, source: str, name: str = "") -> dict[str, Any]:
        """What a plugin would bring. The files that say so are downloaded and read, then thrown away.

        What was read is kept until the list says that the plugin changed. Installing always downloads it again.
        """
        source, name = self._listed(source, name)
        if (known := self._known_view(source, name)) is not None:
            return known
        candidate = self._store.fetch(source, name, look=True)
        try:
            view = _view(candidate.plugin, candidate.contents, programs(candidate.plugin, candidate.contents))
            market, stamp = self._listing_stamp(source, name)
            if market is not None and stamp:
                self._store.marketplaces.keep_parts(market, {name: _found(candidate, stamp)})
            return view
        finally:
            self._store.discard(candidate)

    def _listing_stamp(self, source: str, name: str) -> tuple[Marketplace | None, str]:
        """The list a plugin is in, as it is on this computer, and the state of the plugin in it."""
        market = self._store.marketplaces.checkout(source, float("inf")) if name else None
        if market is None:
            return None, ""
        entry = next((entry for entry in self._store.marketplaces.entries(market) if entry["name"] == name), None)
        return market, _stamp(market, entry) if entry is not None else ""

    def _known_view(self, source: str, name: str) -> dict[str, Any] | None:
        market, stamp = self._listing_stamp(source, name)
        row = self._store.marketplaces.known_parts(market).get(name) if market is not None and stamp else None
        # Another version of Wright may be able to use more of it.
        if not isinstance(row, dict) or row.get("stamp") != stamp or row.get("wright") != __version__:
            return None
        return row["view"] if isinstance(row.get("view"), dict) else None

    def install(self, source: str, name: str = "", agreed: Collection[str] = (), seen: bool = True) -> dict[str, Any]:
        """Install a plugin for a page. The answer may be a question first: which one, or whether its programs may run.

        So are the parts that Wright cannot use, unless they were ``seen``.
        """
        try:
            change = self.prepare(source, name)
        except PluginChoiceError as exc:
            return {"status": "choose", "names": list(exc.names)}
        if not seen and (change.view["unsupported_hooks"] or change.view["problems"]):
            change.cancel()
            return {"status": "confirm", "plugin": change.view, "programs": list(change.new_programs)}
        return self._settle(change, agreed, "installed")

    def update(self, name: str, agreed: Collection[str] = ()) -> dict[str, Any]:
        change = self.prepare_update(name)
        return {"status": "current"} if change is None else self._settle(change, agreed, "updated")

    def _settle(self, change: PluginChange, agreed: Collection[str], done: str) -> dict[str, Any]:
        # What was agreed to is compared with what would be installed now, not with what was shown.
        if missing := [line for line in change.new_programs if line not in agreed]:
            change.cancel()
            return {"status": "confirm", "plugin": change.view, "programs": missing}
        try:
            change.apply()
        except BaseException:
            change.cancel()
            raise
        return {"status": done, "plugin": change.view, "plugins": self.rows()}

    def set_enabled(self, name: str, enabled: bool) -> None:
        self._store.set_enabled(name, enabled)

    def remove(self, name: str) -> dict[str, Any]:
        plugin = self._store.remove(name)
        return {"name": plugin.name, "kept": "" if plugin.commit else str(plugin.root)}

    # Marketplaces

    def marketplaces(self) -> list[dict[str, Any]]:
        """The lists as they were last downloaded; reading them never waits for the network."""
        installed = {name for plugin in self._store.installed() for name in (plugin.name, plugin.listed)}
        return [self._marketplace_view(market, installed) for market in self._store.marketplaces.all()]

    def add_marketplace(self, source: str) -> str:
        return self._store.marketplaces.add(source).name

    def refresh_marketplace(self, name: str) -> None:
        self._store.marketplaces.refresh(name)

    def remove_marketplace(self, name: str) -> None:
        self._store.marketplaces.remove(name)

    def _marketplace_view(self, market: Marketplace, installed: set[str]) -> dict[str, Any]:
        view: dict[str, Any] = {
            "name": market.name, "source": market.source, "folder": market.is_folder, "updated": market.updated or None,
            "official": same_repository(market.source, OFFICIAL_SOURCE), "stale": market.is_older_than(MAX_AGE_SECONDS),
            "problem": "", "plugins": [],
        }
        if not market.updated:
            return view
        try:
            entries = self._store.marketplaces.entries(market)
        except PluginError as exc:
            return {**view, "problem": str(exc)}
        counts = self._store.marketplaces.install_counts(market)
        folders = folders_in(market, entries)
        parts = self._parts_of(market, entries, folders)
        view["plugins"] = [
            {**_listing_view(_with_manifest(entry, folders.get(entry["name"])), counts, installed), "parts": parts.get(entry["name"]),
             "code": code_address(market, entry, folders.get(entry["name"]))}
            for entry in entries
        ]
        for row in view["plugins"]:
            # One that is kept in a repository of its own belongs to whoever has that repository.
            if not row["author"] and row["code"] and row["name"] not in folders:
                row["author"] = row["code"].split("/")[3]
        return view

    def _parts_of(self, market: Marketplace, entries: Sequence[Mapping[str, Any]], folders: Mapping[str, Path]) -> dict[str, dict[str, int]]:
        """How much of each kind the plugins have, as far as that is known without the network."""
        known = self._store.marketplaces.known_parts(market)
        parts, new = {}, {}
        for entry in entries:
            name, stamp = entry["name"], _stamp(market, entry)
            row = known.get(name)
            if isinstance(row, dict) and row.get("stamp") == stamp and stamp:
                parts[name] = row["parts"]
            elif name in folders:
                try:
                    candidate = self._store.fetch(market.source, name, look=True, list_age=float("inf"))
                    parts[name] = _count(candidate)
                except PluginError:
                    parts[name] = {}
                if stamp:
                    new[name] = {"stamp": stamp, "parts": parts[name]}
        if new:
            self._store.marketplaces.keep_parts(market, new)
        return parts

    def look_into(self, market_name: str, names: Collection[str]) -> dict[str, dict[str, int] | None]:
        """What is in some plugins of a list. Those in other repositories are looked at there; nothing for one that cannot be reached."""
        market = self._store.marketplaces.get(market_name)
        entries = {entry["name"]: entry for entry in self._store.marketplaces.entries(market) if entry["name"] in names}

        def look(entry: Mapping[str, Any]) -> dict[str, Any] | None:
            stamp = _stamp(market, entry)
            try:
                candidate = self._store.fetch(market.source, entry["name"], look=True, list_age=float("inf"))
            except PluginError as exc:
                # Read, and there is nothing in it for Wright.
                return {"stamp": stamp, "parts": {}} if error_display(exc)[0] == "error.plugin_empty" else None
            try:
                return _found(candidate, stamp)
            finally:
                self._store.discard(candidate)

        with ThreadPoolExecutor(max_workers=4) as pool:
            found = dict(zip(entries, pool.map(look, entries.values()), strict=True))
        self._store.marketplaces.keep_parts(market, {name: row for name, row in found.items() if row is not None})
        return {name: None if row is None else row["parts"] for name, row in found.items()}

    def _listed(self, source: str, name: str) -> tuple[str, str]:
        """``NAME`` or ``NAME@MARKETPLACE`` as the source of that marketplace and the name in it."""
        wanted, _, market_name = source.strip().partition("@")
        if name or not wanted or "/" in source or ":" in source or Path(source.strip()).expanduser().is_dir():
            return source, name
        markets = self._store.marketplaces
        searched = [markets.get(market_name)] if market_name else markets.all()
        found = []
        for market in searched:
            fresh = markets.newest(market.name)
            if any(entry["name"] == wanted for entry in markets.entries(fresh)):
                found.append(fresh)
        if len(found) > 1:
            names = ", ".join(f"{wanted}@{market.name}" for market in found)
            raise PluginError(f"several marketplaces have {wanted}; name one: {names}")
        if not found:
            where = market_name or ", ".join(market.name for market in searched) or "-"
            raise coded(PluginError(f"there is no plugin {wanted!r} in {where}"), "error.plugin_not_listed", name=wanted, where=where)
        return found[0].source, wanted

    def _change(self, candidate: Candidate, agreed: tuple[str, ...]) -> PluginChange:
        found = programs(candidate.plugin, candidate.contents)
        return PluginChange(self._store, candidate, _view(candidate.plugin, candidate.contents, found),
                            tuple(line for line in found if line not in agreed))

    def _row(self, plugin: InstalledPlugin) -> dict[str, Any]:
        try:
            contents = self._store.contents(plugin)
            return _view(plugin, contents, programs(plugin, contents))
        except PluginError as exc:
            return {**_view(plugin, PluginContents(plugin.name), ()), "problems": [str(exc)]}


def programs(plugin: InstalledPlugin, contents: PluginContents) -> tuple[str, ...]:
    """What a plugin starts or connects to by itself, outside the sandbox, one line each.

    Raises ``PluginError`` for hooks that could not run: a guard that is quietly
    missing would be worse than a plugin that is not installed.
    """
    lines = []
    for name, entry in contents.mcp_servers.items():
        entry = entry if isinstance(entry, dict) else {}
        what = entry.get("url") or shlex.join(mask_mcp_args([str(entry.get("command", "")), *map(str, entry.get("args") or ())]))
        lines.append(f"MCP server {name}: {what}")
    try:
        hooks = read_hook_config(contents.hooks_file) if contents.hooks_file is not None else []
    except LifecycleConfigError as exc:
        raise PluginError(str(exc)) from exc
    variables = plugin_variables(plugin.root, plugin_data_dir(plugin.name))
    lines.extend(f"hook {hook.event}: {shlex.join(mask_mcp_args(expand(list(hook.command), variables)))}" for hook in hooks)
    lines.extend(dict.fromkeys(f"hook {hook.event}: {expand(hook.line, variables)}" for hook in contents.claude_hooks))
    # A version that was only fetched is in another folder than it will be.
    return tuple(line.replace(str(plugin.root), str(_installed_root(plugin))) for line in lines)


_library = PluginLibrary()


def plugin_language_servers() -> list[LanguageServer]:
    """The language servers of the enabled plugins; reads files again only after a change."""
    return [server_of_plugin(name, server) for name, server in _library.language_servers() if not cannot_run(server.command)]


def _idle_servers(contents: PluginContents) -> list[str]:
    """A plugin for a language server does not bring the program itself."""
    reasons = {
        server.name: cannot_run(server.command) or (
            "" if shutil.which(server.command) else f"{server.command} is not installed or not in PATH")
        for server in contents.language_servers
    }
    return [f"language server {name}: {reason}" for name, reason in reasons.items() if reason]


def _installed_root(plugin: InstalledPlugin) -> Path:
    return plugins_dir() / "content" / plugin.name if plugin.commit else plugin.root


def _stamp(market: Marketplace, entry: Mapping[str, Any]) -> str:
    """Changes when a plugin may have; empty for a list whose files can change at any time."""
    if market.is_folder:
        return ""
    source = entry.get("source")
    # One that names no commit is looked at again when the list is.
    pinned = isinstance(source, dict) and source.get("sha")
    return hashlib.sha256(json.dumps([entry, "" if pinned else market.commit], sort_keys=True).encode()).hexdigest()[:20]


def _found(candidate: Candidate, stamp: str) -> dict[str, Any]:
    """What is kept about a plugin that was looked at."""
    row: dict[str, Any] = {"stamp": stamp, "parts": _count(candidate)}
    # Whether the program of a language server is on this computer can change at any time.
    if candidate.contents.language_servers:
        return row
    try:
        view = _view(candidate.plugin, candidate.contents, programs(candidate.plugin, candidate.contents))
    except PluginError:
        return row
    return {**row, "wright": __version__, "view": view}


def _count(candidate: Candidate) -> dict[str, int]:
    """How many of each kind a plugin has, leaving out what it has none of."""
    contents = candidate.contents
    commands = len(_commands(contents))
    parts = {
        "skills": len(contents.skills) - commands, "commands": commands, "agents": len(contents.agents), "mcp_servers": len(contents.mcp_servers),
        "language_servers": len(contents.language_servers), "hooks": len(contents.claude_hooks) or int(contents.hooks_file is not None),
    }
    return {kind: count for kind, count in parts.items() if count}


def _commands(contents: PluginContents) -> list[str]:
    return [skill.id for skill in contents.skills if skill.meta.path is None or skill.meta.path.name != "SKILL.md"]


def _about(contents: PluginContents) -> dict[str, str]:
    """What the skills, commands and subagents of a plugin are for, in its own words."""
    told = {skill.id: skill.meta.description for skill in contents.skills}
    told.update({entry.name: entry.definition.description for entry in contents.agents if entry.definition is not None})
    return {name: " ".join(text.split())[:300] for name, text in told.items() if text.strip()}


def _with_manifest(entry: dict[str, Any], folder: Path | None) -> dict[str, Any]:
    """The lists of Codex only name their plugins; what they are is in the plugins' own files."""
    if folder is None or entry.get("description"):
        return entry
    try:
        manifest = read_manifest(folder, {})
    except PluginError:
        return entry
    shown = manifest.get("interface")
    shown = shown if isinstance(shown, dict) else {}
    # Its name in the list is the one to install it by.
    return {"displayName": shown.get("displayName"), "category": shown.get("category"), **manifest, **entry}


def _listing_view(entry: dict[str, Any], counts: dict[str, int], installed: set[str]) -> dict[str, Any]:
    """What a list says about a plugin. It was written by others, so only the expected kinds of values pass."""

    def text(value: object, limit: int = 200) -> str:
        return " ".join(value.split())[:limit] if isinstance(value, str) else ""

    author, shown = entry.get("author"), entry.get("interface")
    author = text(author.get("name") if isinstance(author, dict) else author)
    title = text(entry.get("displayName")) or text(shown.get("displayName") if isinstance(shown, dict) else "")
    homepage = text(entry.get("homepage"), 500)
    return {
        "name": entry["name"], "title": title or entry["name"], "description": text(entry.get("description"), 1000),
        "category": text(entry.get("category"), 60).lower(), "author": author,
        "homepage": homepage if homepage.startswith("https://") else "", "installs": counts.get(entry["name"], 0),
        "installed": entry["name"] in installed, "unavailable": unknown_origin(entry.get("source")),
    }


def _view(plugin: InstalledPlugin, contents: PluginContents, runs: tuple[str, ...]) -> dict[str, Any]:
    return {
        "name": plugin.name, "version": contents.version, "description": contents.description, "enabled": plugin.enabled,
        "source": plugin.source, "commit": plugin.commit, "ref": plugin.ref,
        "skills": [skill.id for skill in contents.skills], "commands": _commands(contents),
        "agents": [entry.name for entry in contents.agents if entry.definition is not None],
        "about": _about(contents),
        "mcp_servers": list(contents.mcp_servers), "language_servers": [server.name for server in contents.language_servers],
        "programs": list(runs), "unsupported_hooks": list(contents.unsupported_hooks),
        "problems": [*contents.problems, *_idle_servers(contents)],
    }


__all__ = ["PluginChange", "PluginService", "plugin_language_servers", "programs"]
