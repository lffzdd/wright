"""Lists of plugins that the person browses, and the copies of them kept under Wright's home.

``plugins/marketplaces.json`` names them; without that file there is the one of
Anthropic. Each copy is the whole repository, since a list often brings some of
its plugins along. A folder on this computer is read where it is.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...common.errors import coded
from ...core.json_file import changing_json, replace_text
from ...core.lazy_import import lazy_module
from ...core.logger import get_logger
from ...core.remove_tree import remove_tree
from ...core.true_paths import resolved
from ...domain.model.plugin import PluginError
from ..config.plugin_list import plugins_dir
from .plugin_download import download, repository_url, same_repository
from .plugin_files import MARKETPLACES, find_file, read_json

httpx = lazy_module("httpx")
logger = get_logger(__name__)

OFFICIAL_NAME = "claude-plugins-official"
OFFICIAL_SOURCE = "anthropics/claude-plugins-official"
# Names that people know. No other source may add a list under one of them.
_WELL_KNOWN = {
    OFFICIAL_NAME: OFFICIAL_SOURCE,
    "claude-community": "anthropics/claude-plugins-community",
    "knowledge-work-plugins": "anthropics/knowledge-work-plugins",
    "openai-curated": "openai/plugins",
    "trailofbits": "trailofbits/skills",
    "superpowers-marketplace": "obra/superpowers-marketplace",
}
# How often each plugin was installed, published beside the list itself.
_COUNTS_URL = f"https://raw.githubusercontent.com/{OFFICIAL_SOURCE}/refs/heads/stats/stats/plugin-installs.json"
MAX_AGE_SECONDS = 24 * 3600
_NAME_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,62}[A-Za-z0-9])?")
# Two pages, or a page and an install, do not download the same list twice.
_REFRESHING = threading.Lock()


@dataclass(frozen=True)
class Marketplace:
    name: str
    source: str
    root: Path
    # Empty for a folder on this computer.
    commit: str = ""
    # When the copy was made; 0 when there is none yet.
    updated: float = 0

    @property
    def is_folder(self) -> bool:
        return not self.commit and self.updated > 0

    def is_older_than(self, seconds: float) -> bool:
        return not self.is_folder and time.time() - self.updated > seconds


class MarketplaceStore:
    def __init__(self) -> None:
        self._path = plugins_dir() / "marketplaces.json"
        self._copies = plugins_dir() / "marketplaces"

    def all(self) -> list[Marketplace]:
        try:
            rows = _rows(json.loads(self._path.read_text(encoding="utf-8")) if self._path.is_file() else {})
            return [self._marketplace(name, row) for name, row in rows.items()]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            logger.warning("the marketplaces %s cannot be read: %s", self._path, exc)
            return [self._marketplace(name, row) for name, row in _rows({}).items()]

    def get(self, name: str) -> Marketplace:
        found = next((item for item in self.all() if item.name == name), None)
        if found is None:
            raise coded(PluginError(f"there is no marketplace {name!r}"), "error.marketplace_unknown", name=name)
        return found

    def add(self, source: str) -> Marketplace:
        source = source.strip()
        folder = Path(source).expanduser()
        if folder.is_dir():
            root = resolved(folder)
            name = _name_of(root, str(root))
            return self._save(name, {"source": str(root), "folder": True, "updated": time.time()}, new=True)
        url = repository_url(source)
        if found := next((item for item in self.all() if same_repository(item.source, source)), None):
            raise coded(PluginError(f"{found.name} is already added"), "error.marketplace_added", name=found.name)
        return self._download(url, source, "")

    def remove(self, name: str) -> None:
        """Forget a list. Plugins installed from it stay, and still get their updates."""
        self.get(name)
        with changing_json(self._path) as data:
            rows = _rows(data)
            rows.pop(name, None)
            data["marketplaces"] = rows
        remove_tree(self._copies / name)
        remove_tree(self._counts_path(name))
        remove_tree(self._parts_path(name))

    def refresh(self, name: str, older_than: float = 0) -> Marketplace:
        """Get the list again, unless it is newer than so many seconds."""
        with _REFRESHING:
            market = self.get(name)
            if market.is_folder or not market.is_older_than(older_than):
                return market
            fresh = self._download(repository_url(market.source), market.source, name)
        if name == OFFICIAL_NAME:
            self._load_counts(name)
        return fresh

    def checkout(self, source: str, older_than: float = MAX_AGE_SECONDS) -> Marketplace | None:
        """The copy of a source that is one of the lists. An old one will do when no newer one can be had."""
        market = next((item for item in self.all() if not item.is_folder and same_repository(item.source, source)), None)
        return None if market is None else self.newest(market.name, older_than)

    def newest(self, name: str, older_than: float = MAX_AGE_SECONDS) -> Marketplace:
        """The list, downloaded again when it is old. An old copy will do when no newer one can be had."""
        market = self.get(name)
        try:
            return self.refresh(name, older_than)
        except PluginError:
            if not market.updated:
                raise
            logger.warning("the marketplace %s could not be refreshed", name, exc_info=True)
            return market

    def entries(self, market: Marketplace) -> list[dict[str, Any]]:
        listing = find_file(market.root, MARKETPLACES)
        if listing is None:
            raise coded(PluginError(f"{market.source} is not a marketplace: it has no {MARKETPLACES[1]}"),
                        "error.marketplace_none", file=MARKETPLACES[1])
        return [item for item in read_json(listing).get("plugins") or () if isinstance(item, dict) and isinstance(item.get("name"), str)]

    def install_counts(self, market: Marketplace) -> dict[str, int]:
        try:
            counts = json.loads(self._counts_path(market.name).read_text(encoding="utf-8"))
            return {str(name): int(count) for name, count in counts.items()}
        except (OSError, ValueError, TypeError, AttributeError):
            return {}

    def known_parts(self, market: Marketplace) -> dict[str, Any]:
        """What was found in the plugins of a list, by their names: ``{"stamp": …, "parts": …}``."""
        try:
            found = json.loads(self._parts_path(market.name).read_text(encoding="utf-8"))
            return found if isinstance(found, dict) else {}
        except (OSError, ValueError):
            return {}

    def keep_parts(self, market: Marketplace, found: Mapping[str, Any]) -> None:
        """Remember what is in some plugins. It only saves work, so doing without it is fine."""
        try:
            with changing_json(self._parts_path(market.name)) as data:
                data.update(found)
        except (OSError, ValueError) as exc:
            logger.info("what is in the plugins of %s was not saved: %s", market.name, exc)

    def _marketplace(self, name: str, row: Mapping[str, Any]) -> Marketplace:
        root = Path(row["source"]) if row.get("folder") else self._copies / name
        return Marketplace(name, row["source"], root, row.get("commit", ""), row.get("updated", 0))

    def _save(self, name: str, row: dict[str, Any], *, new: bool, copy: Path | None = None) -> Marketplace:
        with changing_json(self._path) as data:
            rows = _rows(data)
            if new and name in rows:
                raise coded(PluginError(f"another marketplace is called {name}; remove it first"), "error.marketplace_name", name=name)
            if not new and name not in rows:
                raise PluginError(f"the marketplace {name!r} was removed")
            if copy is not None:
                target = self._copies / name
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    os.replace(target, copy.parent / "old")
                os.replace(copy, target)
            rows[name] = row
            data["marketplaces"] = rows
        return self._marketplace(name, row)

    def _download(self, url: str, source: str, known_as: str) -> Marketplace:
        plugins_dir().mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=".fetch-", dir=plugins_dir()))
        try:
            copy = work / "repository"
            commit = download(url, "", copy)
            name = _name_of(copy, source)
            if name in _WELL_KNOWN and not same_repository(source, _WELL_KNOWN[name]):
                raise PluginError(f"only {_WELL_KNOWN[name]} may be called {name}")
            remove_tree(copy / ".git")
            # A list that was renamed keeps the name it was added under.
            row = {"source": source, "commit": commit, "updated": time.time()}
            return self._save(known_as or name, row, new=not known_as, copy=copy)
        finally:
            remove_tree(work)

    def _counts_path(self, name: str) -> Path:
        return self._copies / f"{name}.installs.json"

    def _parts_path(self, name: str) -> Path:
        return self._copies / f"{name}.parts.json"

    def _load_counts(self, name: str) -> None:
        """Popularity only sorts the list, so doing without it is fine."""
        try:
            answer = httpx.get(_COUNTS_URL, timeout=10, follow_redirects=True)
            answer.raise_for_status()
            counts = {
                row["plugin"].removesuffix(f"@{name}"): int(row["unique_installs"])
                for row in answer.json()["plugins"] if row["plugin"].endswith(f"@{name}")
            }
            replace_text(self._counts_path(name), json.dumps(counts), mode=0o600)
        except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            logger.info("the install counts of %s are not available: %s", name, exc)


def _rows(data: Mapping[str, Any]) -> dict[str, Any]:
    return dict(data["marketplaces"]) if "marketplaces" in data else {OFFICIAL_NAME: {"source": OFFICIAL_SOURCE}}


def _name_of(root: Path, source: str) -> str:
    listing = find_file(root, MARKETPLACES)
    if listing is None:
        raise coded(PluginError(f"{source} is not a marketplace: it has no {MARKETPLACES[1]}"),
                    "error.marketplace_none", file=MARKETPLACES[1])
    name = read_json(listing).get("name")
    if not isinstance(name, str) or _NAME_RE.fullmatch(name) is None or ".." in name:
        raise PluginError(f"the marketplace's name {name!r} must be letters, digits, dots and hyphens")
    return name


__all__ = ["MAX_AGE_SECONDS", "OFFICIAL_NAME", "OFFICIAL_SOURCE", "Marketplace", "MarketplaceStore"]
