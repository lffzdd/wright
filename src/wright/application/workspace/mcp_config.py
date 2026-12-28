"""MCP servers as configured on disk, for the Settings page.

This reads and edits the files only; whether a server connects is shown per
session. Values of ``env`` and ``headers`` often hold tokens, so they are
never returned: the page sees their names, and an edit that leaves a value
out keeps the stored one. Credentials inside ``args`` or ``url`` are masked,
and the mask sent back stands for the stored value.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Mapping
from typing import Any

from ...domain.gateway.mcp_config import McpConfigStore, McpScope, McpTrust
from ...domain.gateway.secrets import SecretStore
from ...domain.model.mcp import (
    MCP_TRANSPORTS,
    REDACTED,
    mask_mcp_args,
    mask_mcp_url,
    mcp_entry_problem,
    mcp_entry_summary,
    mcp_transport,
)

_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
# Keys that were typed in for a server. The file has only ``${WRIGHT_MCP_…}``.
_KEPT = "WRIGHT_MCP_"
_KEPT_REFERENCE = re.compile(r"\$\{(WRIGHT_MCP_[A-Z0-9_]+)\}")


class McpConfigError(ValueError):
    pass


class McpConfigService:
    def __init__(self, store: McpConfigStore, *, project_trusted: bool, trust: McpTrust | None = None,
                 secrets: SecretStore | None = None) -> None:
        self.store = store
        self._secrets = secrets
        # Every project's servers may start, without an answer for each.
        self.project_trusted = project_trusted
        self._trust = trust

    def approval(self, name: str, entry: object) -> str:
        """``approved``, ``rejected`` or, when nobody was asked about this entry, ``unasked``."""
        answer = self._trust.answer(name, entry) if self._trust is not None else None
        if answer is None:
            return "approved" if self.project_trusted else "unasked"
        return "approved" if answer else "rejected"

    def decide(self, name: str, approved: bool) -> dict[str, Any]:
        """Approve a server of the project as it is now, or refuse it."""
        entry = self._servers("project").get(name)
        if entry is None or self._trust is None:
            raise McpConfigError(f"No project server named {name}")
        self._trust.decide(name, entry, approved)
        return self.describe()

    def describe(self) -> dict[str, Any]:
        layers: dict[str, Any] = {}
        for scope in ("user", "project"):
            path = self.store.path(scope)
            if path is None:
                continue
            try:
                servers = self.store.servers(scope)
                error = None
            except ValueError as exc:
                servers, error = {}, str(exc)
            layers[scope] = {"path": str(path), "error": error, "servers": servers}
        approvals = {name: self.approval(name, entry) for name, entry in layers.get("project", {}).get("servers", {}).items()}
        rows = []
        for scope, layer in layers.items():
            for name, entry in layer["servers"].items():
                approval = approvals[name] if scope == "project" else "approved"
                rows.append({
                    **_public(entry),
                    "name": name,
                    "scope": scope,
                    "file": str(self.store.file_of(scope, name) or layer["path"]),
                    "approval": approval,
                    # An approved project server of the same name replaces the user one.
                    "shadowed": scope == "user" and approvals.get(name) == "approved",
                    "active": approval == "approved",
                })
        return {
            "project_trusted": self.project_trusted,
            "files": {scope: {"path": layer["path"], "error": layer["error"]} for scope, layer in layers.items()},
            "servers": sorted(rows, key=lambda row: (row["name"], row["scope"])),
        }

    def save(self, scope: McpScope, name: str, form: Mapping[str, Any], *, previous: str | None = None,
             secret: Collection[str] = ()) -> dict[str, Any]:
        """Store a server. The values of the names in ``secret`` go where API keys are kept, not into the file."""
        self._check_scope(scope)
        if not _NAME.match(name):
            raise McpConfigError("Name may use letters, digits, '.', '_' and '-' (64 at most)")
        stored = self._servers(scope)
        old_name = previous or name
        old = stored.get(old_name) if isinstance(stored.get(old_name), dict) else {}
        if previous and previous != name and name in stored:
            raise McpConfigError(f"A server named {name} already exists")
        entry = _entry(form, old)
        keep = self._take_secrets(name, entry, secret, self._kept_elsewhere(scope, old_name)) if secret else {}
        # What the user writes here is approved, but editing an entry they were not asked about is no answer.
        approve = scope == "project" and (not old or self.approval(old_name, stored.get(old_name)) == "approved")
        for key, value in keep.items():
            self._secrets.write(key, value)
        self.store.write_server(scope, name, entry)
        if previous and previous != name:
            self.store.write_server(scope, previous, None)
        self._forget_unused(old)
        if approve and self._trust is not None:
            self._trust.decide(name, entry, True)
            if previous and previous != name:
                self._trust.decide(previous, None, None)
        return self.describe()

    def add_entry(self, name: str, entry: Mapping[str, Any]) -> None:
        """Take over a new entry of the user's as it is written. One of the same name stays."""
        if not _NAME.match(name):
            raise McpConfigError("Name may use letters, digits, '.', '_' and '-' (64 at most)")
        if problem := mcp_entry_problem(entry):
            raise McpConfigError(problem)
        if name in self._servers("user"):
            raise McpConfigError(f"A server named {name} already exists")
        self.store.write_server("user", name, entry)

    def set_enabled(self, scope: McpScope, name: str, enabled: bool) -> dict[str, Any]:
        self._check_scope(scope)
        stored = self._servers(scope)
        current = stored.get(name)
        if not isinstance(current, Mapping):
            raise McpConfigError(f"No {scope} server named {name}")
        entry = dict(current)
        if enabled:
            entry.pop("enabled", None)
        else:
            entry["enabled"] = False
        self.store.write_server(scope, name, entry)
        return self.describe()

    def remove(self, scope: McpScope, name: str) -> dict[str, Any]:
        self._check_scope(scope)
        old = self._servers(scope).get(name)
        if name not in self._servers(scope):
            raise McpConfigError(f"No {scope} server named {name}")
        self.store.write_server(scope, name, None)
        self._forget_unused(old)
        if scope == "project" and self._trust is not None:
            self._trust.decide(name, None, None)
        return self.describe()

    def _take_secrets(self, name: str, entry: dict[str, Any], secret: Collection[str], used: set[str]) -> dict[str, str]:
        """Put names in the place of some values of ``env`` and ``headers``; returns the values by those names."""
        taken = {}
        for key in ("env", "headers"):
            for field, value in (entry.get(key) or {}).items():
                # What refers to a variable already is no value to hide.
                if field not in secret or not value or "${" in value:
                    continue
                if self._secrets is None or re.search(r"['\r\n\x00]", value):
                    raise McpConfigError(f"{field} has a character that a key cannot have")
                kept = _KEPT + re.sub(r"[^A-Z0-9]+", "_", f"{name}_{field}".upper())
                # Names that differ only in punctuation must not share a key.
                while kept in used or kept in taken:
                    kept += "_2"
                taken[kept] = value
                entry[key] = {**entry[key], field: f"${{{kept}}}"}
        return taken

    def _forget_unused(self, old: object) -> None:
        """Remove the keys of an entry that no server needs any more."""
        if self._secrets is not None and (gone := _kept_names(old)):
            for name in gone - self._kept_elsewhere():
                self._secrets.write(name, None)

    def _kept_elsewhere(self, scope: McpScope | None = None, name: str = "") -> set[str]:
        """The keys that the servers need, leaving out one of them."""
        return _kept_names([
            entry for layer in ("user", "project") if self.store.path(layer) is not None
            # A mistake in one entry or file must not stop work on another.
            for server, entry in self.store.readable_servers(layer).items() if (layer, server) != (scope, name)
        ])

    def _servers(self, scope: McpScope) -> Mapping[str, Any]:
        try:
            return self.store.servers(scope)
        except ValueError as exc:
            raise McpConfigError(str(exc)) from exc

    def _check_scope(self, scope: str) -> None:
        if scope not in {"user", "project"}:
            raise McpConfigError("Scope must be user or project")
        if self.store.path(scope) is None:
            raise McpConfigError("No project is open")


def _kept_names(value: object) -> set[str]:
    return set(_KEPT_REFERENCE.findall(json.dumps(value, default=str)))


def _public(entry: object) -> dict[str, Any]:
    if not isinstance(entry, Mapping):
        return {"transport": "unknown", "enabled": True, "problem": mcp_entry_problem(entry)}
    transport = mcp_transport(entry)
    env = entry.get("env") if isinstance(entry.get("env"), Mapping) else {}
    headers = entry.get("headers") if isinstance(entry.get("headers"), Mapping) else {}
    return {
        "transport": transport,
        "command": str(entry.get("command") or ""),
        "args": mask_mcp_args([str(item) for item in entry.get("args") or []]) if isinstance(entry.get("args"), list) else [],
        "url": mask_mcp_url(str(entry.get("url") or "")),
        "env": sorted(str(key) for key in env),
        "headers": sorted(str(key) for key in headers),
        "enabled": entry.get("enabled") is not False,
        "problem": mcp_entry_problem(entry),
        "summary": "" if mcp_entry_problem(entry) else mcp_entry_summary(entry),
    }


def _entry(form: Mapping[str, Any], old: Mapping[str, Any]) -> dict[str, Any]:
    transport = form.get("transport")
    if transport not in MCP_TRANSPORTS:
        raise McpConfigError("Transport must be stdio, http or sse")
    entry: dict[str, Any] = {}
    if transport == "stdio":
        command = str(form.get("command") or "").strip()
        if not command:
            raise McpConfigError("stdio needs a command")
        args = form.get("args") or []
        if not isinstance(args, list) or not all(isinstance(item, str) for item in args):
            raise McpConfigError("args must be a list of strings")
        entry.update(type="stdio", command=command)
        if args:
            stored = old.get("args") if isinstance(old.get("args"), list) else []
            entry["args"] = _unmask(args, mask_mcp_args([str(item) for item in stored]), stored)
        values = _merge(form.get("env"), old.get("env"), "env")
        if values:
            entry["env"] = values
    else:
        url = str(form.get("url") or "").strip()
        if not re.match(r"^(https?://|\$\{)\S+$", url):
            raise McpConfigError("url must start with http:// or https://")
        url = _unmask([url], [mask_mcp_url(str(old.get("url") or ""))], [old.get("url")])[0]
        entry.update(type=transport, url=url)
        values = _merge(form.get("headers"), old.get("headers"), "headers")
        if values:
            entry["headers"] = values
    enabled = form.get("enabled")
    if enabled is None:
        enabled = old.get("enabled") is not False
    elif not isinstance(enabled, bool):
        raise McpConfigError("enabled must be true or false")
    if enabled is False:
        entry["enabled"] = False
    # The page does not show these; saving it must not drop what the file says.
    for name in ("timeout", "startup_timeout"):
        if form.get(name, old.get(name)) is not None:
            entry[name] = form.get(name, old.get(name))
    if problem := mcp_entry_problem(entry):
        raise McpConfigError(problem)
    return entry


def _unmask(given: list[str], shown: list[str], stored: list[Any]) -> list[str]:
    """Put stored values back where the form still holds their mask."""
    originals = dict(zip(shown, stored, strict=True))
    result: list[str] = []
    for index, item in enumerate(given):
        if REDACTED not in item:
            result.append(item)
        elif shown[index:index + 1] == [item]:
            result.append(str(stored[index]))
        elif shown.count(item) == 1:
            result.append(str(originals[item]))
        else:
            raise McpConfigError(f"Enter the hidden value again: {item}")
    return result


def _merge(given: object, stored: object, label: str) -> dict[str, str]:
    """Names from the form; a missing value keeps the stored one."""
    if given is None:
        return {}
    if not isinstance(given, Mapping):
        raise McpConfigError(f"{label} must be an object")
    previous = stored if isinstance(stored, Mapping) else {}
    merged: dict[str, str] = {}
    for key, value in given.items():
        key = str(key).strip()
        if not key:
            continue
        if value is None:
            if key not in previous:
                raise McpConfigError(f"{label}.{key} needs a value")
            merged[key] = str(previous[key])
        elif isinstance(value, str):
            merged[key] = value
        else:
            raise McpConfigError(f"{label}.{key} must be text")
    return merged


__all__ = ["McpConfigError", "McpConfigService"]
