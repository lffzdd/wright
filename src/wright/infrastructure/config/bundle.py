"""Selective, validated backups of the configuration managed by Settings."""

from __future__ import annotations

import hashlib
import json
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import urlsplit

from ...core.file_lock import FileLock
from ...core.paths import (
    project_id,
    project_mcp_config_path,
    project_permission_settings_path,
    project_settings_path,
    user_mcp_config_path,
    user_preferences_path,
    user_settings_path,
)
from ...domain.model.llm.providers import providers_from_config
from ...domain.model.mcp import mask_mcp_args
from ...domain.policy.permission.settings import PermissionSettings
from ...domain.policy.settings import flatten, validate_write
from ..permission_transaction import atomic_write, read_bytes, transaction
from .permission_store import default_settings_path, packaged_permission_document
from .provider_store import JsonProviderConfigStore

CATEGORIES = ("preferences", "settings", "permissions", "providers", "mcp", "hooks")
_PREFS = {
    "interface_language", "theme", "inspector_open", "inspector_width", "sidebar_open", "sidebar_width", "sidebar_rows",
    "thought_style", "turn_steps",
}
_MCP_FIELDS = {"type", "command", "args", "url", "enabled", "timeout", "startup_timeout"}
_MISSING = object()


def _object(value) -> dict:
    if not isinstance(value, dict):
        raise TypeError("Configuration sections must be JSON objects")
    return value


def _read(data: bytes | None) -> dict:
    return _object(json.loads(data)) if data else {}


def _change_keys(old: dict, new: dict, prefix: str = "") -> list[str]:
    keys = []
    for key in sorted(old.keys() | new.keys()):
        before, after = old.get(key, _MISSING), new.get(key, _MISSING)
        name = f"{prefix}.{key}" if prefix else key
        if isinstance(before, dict) and isinstance(after, dict):
            keys.extend(_change_keys(before, after, name))
        elif before != after:
            keys.append(name)
    return keys


def _url(value: str) -> None:
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password or parts.query:
        raise ValueError("Imported endpoints require an HTTP(S) URL without embedded credentials")


def _mcp_servers(raw: dict, old: dict, *, exporting: bool) -> dict:
    servers = {}
    for name, entry in _object(raw.get("mcpServers", {})).items():
        entry = _object(entry)
        clean = {k: entry[k] for k in _MCP_FIELDS if k in entry}
        if exporting and isinstance(clean.get("args"), list):
            # A hidden value cannot be used on import, but it must not leave this machine.
            clean["args"] = mask_mcp_args([str(arg) for arg in clean["args"]])
        if clean.get("url"):
            try:
                _url(clean["url"])
            except ValueError:
                if exporting:
                    continue
                raise
        if not exporting:
            if set(entry) - _MCP_FIELDS:
                raise ValueError("MCP backups cannot carry credential fields")
            if not clean.get("command") and not clean.get("url"):
                raise ValueError("Each MCP server needs a command or URL")
            if clean.get("type") not in {None, "stdio", "http", "sse", "streamable-http"}:
                raise ValueError("Unsupported MCP transport")
            if not isinstance(clean.get("args", []), list) or any(not isinstance(arg, str) for arg in clean.get("args", [])):
                raise ValueError("MCP arguments must be strings")
            if "enabled" in clean and not isinstance(clean["enabled"], bool):
                raise ValueError("MCP enabled must be true or false")
            previous = _object(old.get("mcpServers", {})).get(name, {})
            kept = previous.get("args")
            # Never hand a stored credential to another program: only the same server gets it back.
            same_server = all(previous.get(key) == clean.get(key) for key in ("type", "url", "command"))
            if same_server and isinstance(kept, list) and mask_mcp_args([str(arg) for arg in kept]) == clean.get("args"):
                clean["args"] = kept
            address = ("type", "url", "command", "args")
            if all(previous.get(key) == clean.get(key) for key in address):
                for key in ("headers", "env"):
                    if key in previous:
                        clean[key] = previous[key]
        servers[name] = clean
    return {"mcpServers": servers}


class ConfigBundle:
    def __init__(self, project: Path | None):
        self.identity = project_id(project) if project else None
        self.paths = {
            "preferences": {"user": user_preferences_path()},
            "settings": {"user": user_settings_path()},
            "permissions": {"user": default_settings_path()},
            "providers": {"user": JsonProviderConfigStore().path()},
            "mcp": {"user": user_mcp_config_path()},
            "hooks": {"user": user_settings_path()},
        }
        if project is not None:
            self.paths["settings"]["project"] = project_settings_path(project)
            self.paths["permissions"]["project"] = project_permission_settings_path(project)
            self.paths["mcp"]["project"] = project_mcp_config_path(project)

    def export(self, categories: list[str]) -> dict:
        self._categories(categories)
        with transaction():
            return {
                "version": 1, "project": self.identity,
                "categories": {
                    category: {scope: self._export(category, _read(read_bytes(path)), scope)
                               for scope, path in self.paths[category].items()}
                    for category in categories
                },
            }

    def _export(self, category: str, raw: dict, scope: str) -> dict:
        if category == "preferences":
            return {key: raw[key] for key in _PREFS if key in raw}
        if category == "settings":
            result = {}
            for key, value in flatten(raw).items():
                if key.startswith("hooks."):
                    continue
                try:
                    result[key] = validate_write(scope, key, value)
                except ValueError:
                    continue
            return result
        if category == "hooks":
            return {"config": raw.get("hooks", {}).get("config")}
        if category == "mcp":
            return _mcp_servers(raw, {}, exporting=True)
        if category == "providers":
            entries = {}
            for name, entry in _object(raw.get("providers", {})).items():
                clean = {key: value for key, value in _object(entry).items()
                         if key in {"name", "base_url", "protocol", "enabled", "key_env", "needs_key", "model_protocols"}}
                if clean.get("base_url"):
                    try:
                        _url(clean["base_url"])
                    except ValueError:
                        continue
                entries[name] = clean
            return {"providers": entries}
        return {key: raw[key] for key in ("version", "mode", "permissions") if key in raw}

    @staticmethod
    def _categories(categories: list[str]) -> None:
        if not categories or not set(categories) <= set(CATEGORIES):
            raise ValueError("Select one or more supported configuration categories")

    def apply(self, categories: list[str], document: dict | None, expected: str | None = None) -> dict:
        self._categories(categories)
        source = {}
        if document is not None:
            if document.get("version") != 1:
                raise ValueError("Unsupported settings backup version")
            source = _object(document.get("categories"))
            if not set(categories) <= set(source):
                raise ValueError("The backup is missing a selected category")
        paths = {path.resolve() for category in categories for path in self.paths[category].values()}
        with transaction(), ExitStack() as locks:
            for path in sorted(paths):
                path.parent.mkdir(parents=True, exist_ok=True)
                locks.enter_context(FileLock(path.with_name(f"{path.name}.lock")))
            old = {path: read_bytes(path) for path in paths}
            changes = {path: _read(data) for path, data in old.items()}
            for category in categories:
                layers = _object(source[category]) if document is not None else {}
                for scope, path in self.paths[category].items():
                    if document is not None and scope not in layers:
                        continue
                    if scope == "project" and document is not None and document.get("project") != self.identity:
                        raise ValueError("Project settings can only be imported into the project they came from")
                    path = path.resolve()
                    next_value = _object(layers.get(scope, {}))
                    changes[path] = self._apply_category(category, scope, next_value, changes[path])
            serialized = {path: json.dumps(value, indent=2, sort_keys=True).encode() for path, value in changes.items()}
            changed = [path for path, value in changes.items() if value != _read(old[path])]
            digest = hashlib.sha256()
            for path in sorted(changed):
                digest.update(str(path).encode() + b"\0" + (old[path] or b"") + b"\0" + serialized[path])
            revision = digest.hexdigest()
            if expected is not None:
                if expected != revision:
                    raise ValueError("Configuration changed. Preview the changes again.")
                self._write(changed, old, serialized)
            return {
                "revision": revision,
                "files": [str(path) for path in changed],
                "changes": [
                    {"path": str(path), "keys": _change_keys(_read(old[path]), changes[path])}
                    for path in changed
                ],
                "applied": expected is not None,
            }

    @staticmethod
    def _write(paths, old, new) -> None:
        written = []
        try:
            for path in paths:
                atomic_write(path, new[path])
                written.append(path)
        except Exception:
            for path in reversed(written):
                before = old[path]
                if before is None:
                    path.unlink()
                else:
                    atomic_write(path, before)
            raise

    def _apply_category(self, category: str, scope: str, value: dict, old: dict) -> dict:
        if category == "preferences":
            if not set(value) <= _PREFS:
                raise ValueError("Unknown interface preference")
            if "theme" in value and value["theme"] not in {"light", "dark", "system"}:
                raise ValueError("Unknown theme")
            if "sidebar_rows" in value and not (
                isinstance(value["sidebar_rows"], list) and all(isinstance(row, str) for row in value["sidebar_rows"])
            ):
                raise ValueError("Unknown sidebar rows")
            if "thought_style" in value and value["thought_style"] not in {"quiet", "lead"}:
                raise ValueError("Unknown thought style")
            if "turn_steps" in value and value["turn_steps"] not in {"fold", "expand"}:
                raise ValueError("Unknown turn steps view")
            return value
        if category == "settings":
            result = {}
            for key, raw in value.items():
                if key.startswith("hooks."):
                    raise ValueError("Select Hooks to import hook configuration")
                item = validate_write(scope, key, raw)
                section, name = key.split(".", 1)
                if item is not None:
                    result.setdefault(section, {})[name] = item
            if "hooks" in old:
                result["hooks"] = old["hooks"]
            return result
        if category == "hooks":
            config = validate_write("user", "hooks.config", value.get("config"))
            result = dict(old)
            if config:
                result["hooks"] = {"config": config}
            else:
                result.pop("hooks", None)
            return result
        if category == "mcp":
            return _mcp_servers(value, old, exporting=False)
        if category == "providers":
            entries = _object(value.get("providers", {}))
            if self._export("providers", value, scope) != {"providers": entries}:
                raise ValueError("Provider backup contains unsupported fields or credentials")
            providers_from_config(entries)
            return {"providers": entries}
        if not value and scope == "user":
            result = packaged_permission_document()
        else:
            result = value or {"version": 2, "mode": "default", "permissions": {"allow": [], "ask": [], "deny": []}}
        if set(result) - {"version", "mode", "permissions"}:
            raise ValueError("Invalid permission backup")
        parsed = PermissionSettings.from_dict(result)
        if any(rule.kind == "shell" or (scope == "user" and rule.root_kind == "workspace") for rule in parsed.allow):
            raise ValueError("The backup contains a session-only permission")
        if scope == "project" and any(rule.project_id and rule.project_id != self.identity for rule in parsed.allow):
            raise ValueError("A permission in the backup belongs to another project")
        if result == self._export("permissions", old, scope):
            return old
        return result
