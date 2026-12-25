"""The list of installed plugins, ``plugins/installed.json`` under Wright's home."""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...core.file_lock import FileLock
from ...core.json_file import replace_text
from ...core.logger import get_logger
from ...core.paths import wright_home
from ...core.true_paths import resolved
from ...domain.model.plugin import InstalledPlugin, PluginError

logger = get_logger(__name__)
_LOCK = threading.RLock()


def plugins_dir() -> Path:
    return wright_home() / "plugins"


def plugin_list_path() -> Path:
    return plugins_dir() / "installed.json"


def plugin_folders() -> list[Path]:
    """Everything that belongs to plugins: their list, the copies, and folders used in place."""
    linked = (item.root for item in installed_plugins() if not item.commit)
    return [resolved(path) for path in (plugins_dir(), *linked) if path.is_dir()]


def installed_plugins() -> list[InstalledPlugin]:
    path = plugin_list_path()
    try:
        if not path.is_file():
            return []
        rows = json.loads(path.read_text(encoding="utf-8"))["plugins"]
        return [_from_row(name, row) for name, row in sorted(rows.items())]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        logger.warning("the list of plugins %s cannot be read: %s", path, exc)
        return []


class PluginListChange:
    """Read the list, let the caller change it, and store it; one process at a time."""

    def __init__(self) -> None:
        self._path = plugin_list_path()
        self._lock = FileLock(self._path.with_name(".installed.lock"))

    def __enter__(self) -> dict[str, Any]:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        _LOCK.acquire()
        try:
            self._lock.acquire()
        except BaseException:
            _LOCK.release()
            raise
        try:
            self._rows = json.loads(self._path.read_text(encoding="utf-8"))["plugins"] if self._path.is_file() else {}
        except (ValueError, KeyError, TypeError) as exc:
            self._lock.release()
            _LOCK.release()
            raise PluginError(f"{self._path} is damaged: {exc}") from exc
        except BaseException:
            self._lock.release()
            _LOCK.release()
            raise
        return self._rows

    def __exit__(self, kind, value, trace) -> None:
        try:
            if kind is None:
                replace_text(self._path, json.dumps({"plugins": self._rows}, ensure_ascii=False, indent=2) + "\n", mode=0o600)
        finally:
            self._lock.release()
            _LOCK.release()


def plugin_row(plugin: InstalledPlugin) -> dict[str, Any]:
    return {"source": plugin.source, "path": str(plugin.root), "commit": plugin.commit, "ref": plugin.ref,
            "listed": plugin.listed, "enabled": plugin.enabled, "entry": dict(plugin.entry)}


def _from_row(name: str, row: Mapping[str, Any]) -> InstalledPlugin:
    return InstalledPlugin(
        name, Path(row["path"]), row["source"], row.get("listed", ""), row.get("commit", ""), row.get("ref", ""),
        row.get("enabled") is not False, row.get("entry") or {},
    )
