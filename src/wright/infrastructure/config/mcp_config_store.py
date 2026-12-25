"""Edit ``mcp.json`` files one server at a time."""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path
from typing import Any

from ...core.file_lock import FileLock
from ...core.json_file import replace_text
from ...core.paths import (
    project_mcp_config_path,
    shared_mcp_config_path,
    user_mcp_config_path,
)
from ...domain.gateway.mcp_config import McpConfigUnreadable, McpScope

_LOCK = threading.RLock()


class JsonMcpConfigStore:
    def __init__(self, project_root: Path | None) -> None:
        self.project_root = project_root

    def path(self, scope: McpScope) -> Path | None:
        if scope == "user":
            return user_mcp_config_path()
        return project_mcp_config_path(self.project_root) if self.project_root is not None else None

    def _files(self, scope: McpScope) -> list[Path]:
        """Every file of a scope; an entry of a later one counts."""
        target = self.path(scope)
        if target is None:
            return []
        shared = [shared_mcp_config_path(self.project_root)] if scope == "project" and self.project_root is not None else []
        return [path for path in (*shared, target) if path.is_file()]

    def servers(self, scope: McpScope) -> Mapping[str, Any]:
        return {name: entry for path in self._files(scope) for name, entry in _servers(path).items()}

    def readable_servers(self, scope: McpScope) -> dict[str, object]:
        """The servers of the files that can be read, for a caller that reports the others itself."""
        found: dict[str, object] = {}
        for path in self._files(scope):
            with suppress(McpConfigUnreadable):
                found.update(_servers(path))
        return found

    def file_of(self, scope: McpScope, name: str) -> Path | None:
        return next((path for path in reversed(self._files(scope)) if name in _servers(path)), None)

    def write_server(self, scope: McpScope, name: str, entry: Mapping[str, Any] | None) -> None:
        if self.path(scope) is None:
            raise McpConfigUnreadable("No project is open")
        if entry is None:
            # Otherwise the entry it replaced would be back.
            for path in self._files(scope):
                if name in _servers(path):
                    self._write(scope, path, name, None)
            return
        self._write(scope, self.file_of(scope, name) or self.path(scope), name, entry)

    @staticmethod
    def _write(scope: McpScope, target: Path, name: str, entry: Mapping[str, Any] | None) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK, FileLock(target.with_name(f"{target.name}.lock")):
            data = dict(_load(target)) if target.is_file() else {}
            servers = data.get("mcpServers")
            servers = dict(servers) if isinstance(servers, dict) else {}
            if entry is None:
                servers.pop(name, None)
            else:
                servers[name] = dict(entry)
            data["mcpServers"] = servers
            # The user file may hold tokens in env or headers.
            replace_text(target, json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                         mode=0o600 if scope == "user" else 0o644)


def _servers(path: Path) -> dict[str, Any]:
    servers = _load(path).get("mcpServers", {})
    if not isinstance(servers, dict):
        raise McpConfigUnreadable(f"{path}: mcpServers must be an object")
    return servers


def _load(path: Path) -> Mapping[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise McpConfigUnreadable(f"Could not read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise McpConfigUnreadable(f"{path} must contain a JSON object")
    return data


__all__ = ["JsonMcpConfigStore"]
