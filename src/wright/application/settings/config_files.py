"""Wright's own configuration files, by name: read one to look at it, or open
it in the person's editor.

Callers name a file ("settings", "keys", ...), never a path, so nothing else
on disk can be read or opened through here. API key values are masked.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...domain.gateway.file_opener import FileOpenError, IFileOpener

READ_LIMIT = 256 * 1024
MASKED = frozenset({"keys"})
_ASSIGNMENT = re.compile(r"^(\s*(?:export\s+)?[A-Za-z_][A-Za-z0-9_]*\s*=\s*)(.*)$")


class ConfigFileError(ValueError):
    pass


class UnknownConfigFile(ConfigFileError):
    pass


def mask_env(text: str) -> str:
    """Keeps names and comments; each value becomes dots plus, for long ones, its last four characters."""
    lines = []
    for line in text.splitlines(keepends=True):
        found = _ASSIGNMENT.match(line.rstrip("\r\n"))
        if not found or line.lstrip().startswith("#"):
            lines.append(line)
            continue
        value = found.group(2).strip().strip("\"'")
        hidden = f"••••••••{value[-4:]}" if len(value) >= 12 else "••••••••" if value else ""
        ending = line[len(line.rstrip("\r\n")):]
        lines.append(f"{found.group(1)}{hidden}{ending}")
    return "".join(lines)


class ConfigFiles:
    def __init__(self, paths: Mapping[str, Path | None], opener: IFileOpener) -> None:
        self._paths = {key: path for key, path in paths.items() if path is not None}
        self._opener = opener

    def read(self, key: str) -> dict[str, Any]:
        path = self._path(key)
        view: dict[str, Any] = {"key": key, "path": str(path), "exists": path.is_file(), "masked": key in MASKED}
        if not view["exists"]:
            return {**view, "text": "", "truncated": False}
        try:
            with path.open("rb") as handle:
                data = handle.read(READ_LIMIT + 1)
        except OSError as exc:
            raise ConfigFileError(f"Could not read {path}: {exc}") from exc
        text = data[:READ_LIMIT].decode("utf-8", errors="replace")
        return {**view, "text": mask_env(text) if key in MASKED else text, "truncated": len(data) > READ_LIMIT}

    def open(self, key: str) -> dict[str, Any]:
        """Opens the file in the default editor; one not created yet shows its nearest folder instead."""
        path = self._path(key)
        try:
            if path.is_file():
                self._opener.open_text(path)
                return {"key": key, "opened": "file"}
            folder = next((parent for parent in path.parents if parent.is_dir()), None)
            if folder is None:
                raise ConfigFileError(f"No folder of {path} exists")
            self._opener.show_folder(folder)
            return {"key": key, "opened": "folder", "folder": str(folder)}
        except FileOpenError as exc:
            raise ConfigFileError(f"Could not open {path}: {exc}") from exc

    def open_existing(self, key: str, *, suffix: str) -> dict[str, Any]:
        """Opens a file whose path is a setting, so may name anything.

        Some systems run what they open. Only an existing ``suffix`` file is opened, also
        after following links, and never a folder in its place.
        """
        path = self._path(key)
        if not path.is_file():
            raise ConfigFileError(f"{path} does not exist")
        if any(item.suffix.lower() != suffix for item in (path, path.resolve())):
            raise ConfigFileError(f"Only a {suffix} file can be opened from here: {path}")
        return self.open(key)

    def _path(self, key: str) -> Path:
        path = self._paths.get(key)
        if path is None:
            raise UnknownConfigFile(f"Unknown configuration file {key!r}")
        return path


__all__ = ["READ_LIMIT", "ConfigFileError", "ConfigFiles", "UnknownConfigFile", "mask_env"]
