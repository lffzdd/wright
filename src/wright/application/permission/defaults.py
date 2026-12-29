"""What new sessions start with: the default permission mode and the stored rules.

The Settings page reads and edits these without a session. Edits only touch
the user and project files through the repository, which validates the whole
file before and after each change and refuses anything that does not parse.
Allow rules added here are bound to an explicitly selected resource. Removing a rule never grants access; the
mode decides again. Built-in deny rules stay locked.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any, get_args
from uuid import uuid4

from ...domain.gateway.permissions import PermissionRepository
from ...domain.policy.permission.egress import decide_egress
from ...domain.policy.permission.hosts import is_private_literal
from ...domain.policy.permission.read_only import read_only_catalog
from ...domain.policy.permission.rule_names import names_a_tool, suggested_rule
from ...domain.policy.permission.scope import AccessScope
from ...domain.policy.permission.settings import (
    PermissionConfiguration,
    PermissionMode,
    PermissionRule,
    command_dialect,
    direct_command_argv,
)

PERMISSION_MODES: tuple[str, ...] = get_args(PermissionMode)
_BUILTIN = "builtin"


class PermissionDefaultsError(ValueError):
    """An edit that the permission files cannot take."""


class PermissionDefaults:
    def __init__(
        self,
        repository: PermissionRepository,
        *,
        settings_path: str,
        project_settings_path: str | None = None,
        project_root: Path | None = None,
        backend=None,
    ) -> None:
        self.repository = repository
        self.settings_path = settings_path
        self.project_settings_path = project_settings_path
        self.project_root = project_root
        self.backend = backend

    @property
    def has_project(self) -> bool:
        return bool(self.repository.project_identity)

    def describe(self) -> dict[str, Any]:
        try:
            settings, _ = self.repository.read()
        except (ValueError, TypeError, OSError) as exc:
            raise PermissionDefaultsError(f"Could not read permission settings: {exc}") from exc
        rules = [
            *(_read_only_rows() if settings.read_only_commands else ()),
            *(_row(rule, "allow") for rule in settings.allow),
            *(_row(rule, "ask") for rule in settings.ask),
            *(_row(rule, "deny") for rule in settings.deny),
        ]
        return {
            "mode": settings.mode,
            "modes": list(PERMISSION_MODES),
            "path": self.settings_path,
            "project_path": self.project_settings_path,
            "project": self.has_project,
            "rules": rules,
            "read_only_commands": settings.read_only_commands,
        }

    def set_mode(self, mode: str) -> dict[str, Any]:
        if mode not in PERMISSION_MODES:
            raise PermissionDefaultsError(f"Unknown permission mode {mode!r}; choose one of {', '.join(PERMISSION_MODES)}")
        self._apply(lambda: self.repository.set_default_mode(mode))
        return self.describe()

    def set_read_only_commands(self, enabled: bool) -> dict[str, Any]:
        self._apply(lambda: self.repository.set_read_only_commands(bool(enabled)))
        return self.describe()

    def add_rule(self, text: str, effect: str, scope: str) -> dict[str, Any]:
        text = text.strip()
        if effect not in {"deny", "ask"}:
            raise PermissionDefaultsError("Only deny and ask rules can be added; allow rules come from approvals")
        if not text or "\n" in text:
            raise PermissionDefaultsError("Write one rule, such as shell(rm -rf *) or read(**/.env)")
        self._check_scope(scope)
        self._apply(lambda: self.repository.add_restriction(text, effect, scope))
        return self.describe()

    def add_allow(self, resource: dict[str, Any], scope: str) -> dict[str, Any]:
        return self._save_allow(self._allow_rule(resource, scope), scope)

    def has_allow(self, resource: dict[str, Any], scope: str) -> bool:
        """Whether such a rule is stored already. Raises PermissionDefaultsError for one that cannot be."""
        return self._stored(self._allow_rule(resource, scope))

    def _stored(self, rule: PermissionRule) -> bool:
        rule = _bare(rule)
        try:
            rule.validate_grant()
            settings, _ = self.repository.read()
        except (ValueError, TypeError, OSError) as exc:
            raise PermissionDefaultsError(str(exc)) from exc
        return any(_bare(stored) == rule for stored in settings.allow)

    def add_offered(self, record: Mapping[str, object], scope: str) -> dict[str, Any]:
        """Save the rule that a refused call was found to need; ``record`` is what Wright kept with that call."""
        return self._save_allow(self._offered(record, scope), scope)

    def has_offered(self, record: Mapping[str, object], scope: str) -> bool:
        return self._stored(self._offered(record, scope))

    def _offered(self, record: Mapping[str, object], scope: str) -> PermissionRule:
        self._check_scope(scope)
        try:
            return PermissionRule.from_persistent(dict(record))
        except (ValueError, TypeError) as exc:
            raise PermissionDefaultsError(str(exc)) from exc

    def opens_host(self, host: str, port: int, *, with_rule: bool = False) -> bool:
        """Whether commands reach a host without a question, as the rules are or ``with_rule`` for it added."""
        try:
            settings, _ = self.repository.read()
            current = PermissionConfiguration.from_settings(settings)
            if with_rule:
                current = replace(current, allow=(*current.allow, PermissionRule.host_grant(host, port)))
        except (ValueError, TypeError, OSError) as exc:
            raise PermissionDefaultsError(str(exc)) from exc
        return decide_egress(host, port, private=is_private_literal(host), settings=current).verdict == "allow"

    def has_restriction(self, text: str, effect: str) -> bool:
        return any(row["effect"] == effect and row["text"] == text for row in self.describe()["rules"])

    def _allow_rule(self, resource: dict[str, Any], scope: str) -> PermissionRule:
        self._check_scope(scope)
        if resource.get("kind") == "command":
            return self._command_allow(resource.get("command"))
        if resource.get("kind") == "network":
            host = resource.get("host")
            if not isinstance(host, str) or not host.strip():
                raise PermissionDefaultsError("Enter a network host or host and port")
            try:
                rule = PermissionRule.host_grant_from_text(host.strip())
            except ValueError as exc:
                raise PermissionDefaultsError(str(exc)) from exc
            return rule
        if resource.get("kind") == "website":
            try:
                rule = PermissionRule.website_grant(str(resource.get("host") or ""))
            except ValueError as exc:
                raise PermissionDefaultsError(str(exc)) from exc
            return rule
        kind, raw = resource.get("kind"), resource.get("path")
        operations = resource.get("operations")
        if kind not in ("file", "directory") or not isinstance(raw, str) or not raw.strip():
            raise PermissionDefaultsError("Choose a file or directory and enter its path")
        if operations not in (["file_read"], ["file_read", "file_write"]):
            raise PermissionDefaultsError("Choose read-only or read and write access")
        path = Path(raw.strip()).expanduser()
        if not path.is_absolute():
            if scope != "project" or self.project_root is None:
                raise PermissionDefaultsError("A user rule requires an absolute path")
            path = self.project_root / path
        try:
            path = path.resolve()
            protected = tuple(Path(value) for value in self.repository.protected_paths())
            extensions = tuple(Path(value) for value in self.repository.extension_paths())
            boundary = AccessScope(self.project_root or Path.home(), protected=protected, extensions=extensions)
            if boundary.classify(path, write="file_write" in operations).value == "forbidden":
                raise PermissionDefaultsError("Protected permission resources cannot be authorized")
            if kind == "directory" and "file_write" in operations and Path.home().resolve().is_relative_to(path):
                raise PermissionDefaultsError("A writable grant cannot cover the home directory or an ancestor")
            rule = PermissionRule(
                "*", kind=kind, root=str(path if kind == "directory" else path.parent),
                pattern="" if kind == "directory" else path.name, operations=tuple(operations),
                exact=kind == "file", recursive=kind == "directory",
            )
        except (OSError, ValueError, RuntimeError) as exc:
            raise PermissionDefaultsError(str(exc)) from exc
        return rule

    def _command_allow(self, command: object) -> PermissionRule:
        if self.backend is None or not isinstance(command, str) or not command.strip():
            raise PermissionDefaultsError("Enter a literal Shell command or an executable with an argument prefix")
        cwd = self.backend.cwd()
        args = direct_command_argv(command.strip(), dialect=command_dialect(cwd.value))
        if not args:
            raise PermissionDefaultsError("Command grants require one literal POSIX command")
        executable = self.backend.resolve_executable(args[0], cwd=cwd)
        if not executable:
            raise PermissionDefaultsError("The executable could not be resolved")
        target = self.backend.resolve_path(executable, cwd=cwd)
        protected = tuple(Path(path) for path in self.repository.protected_paths())
        scope = AccessScope(Path(cwd.value), protected=protected)
        return PermissionRule(
            "shell", kind="command", argv=(executable, *args[1:]), cwd=cwd.value,
            command_match="argv_prefix" if len(args) > 1 else "executable",
            execution_mode="sandbox", sandbox_key=scope.shell_fingerprint("sandbox"), operations=("shell",),
            executable_target=target.value,
        )

    def _save_allow(self, rule: PermissionRule, scope: str) -> dict[str, Any]:
        stamped = replace(
            rule, id=uuid4().hex, lifetime=scope, source="settings",
            project_id=self.repository.project_identity if scope == "project" else "",
        )
        def write() -> None:
            stamped.validate_grant()
            self.repository.add((stamped.to_persistent(),), scope)
        self._apply(write)
        return self.describe()

    def remove_rule(self, rule_id: str, scope: str) -> dict[str, Any]:
        self._check_scope(scope)
        current = self.describe()["rules"]
        match = next((row for row in current if row["id"] == rule_id and row["scope"] == scope), None)
        if match is None:
            raise PermissionDefaultsError("That rule is no longer there")
        if match["locked"]:
            raise PermissionDefaultsError("Built-in deny rules cannot be removed")
        self._apply(lambda: self.repository.remove(rule_id, scope))
        return self.describe()

    def _check_scope(self, scope: str) -> None:
        if scope not in {"user", "project"}:
            raise PermissionDefaultsError("Scope must be user or project")
        if scope == "project" and not self.has_project:
            raise PermissionDefaultsError("No project is open")

    @staticmethod
    def _apply(change) -> None:
        try:
            change()
        except (ValueError, TypeError) as exc:
            # The file is left as it was: the repository validates before writing.
            raise PermissionDefaultsError(str(exc)) from exc


def _bare(rule: PermissionRule) -> PermissionRule:
    """What it allows, without where it came from."""
    return replace(rule, id="", lifetime="user", source="", project_id="")


def _row(rule: PermissionRule, effect: str) -> dict[str, Any]:
    return {
        "id": rule.id,
        "effect": effect,
        "scope": rule.lifetime,
        "text": _text(rule),
        "description": rule.describe(),
        "locked": rule.source == _BUILTIN,
        # Kept and shown, but it never applies: no tool has the name it gives.
        "no_effect": not names_a_tool(rule),
        "suggestion": "" if names_a_tool(rule) else suggested_rule(rule, effect),
    }


def _read_only_rows() -> list[dict[str, Any]]:
    """Built-in allows, shown and locked like the built-in denies."""
    rows = []
    for program, excluded in read_only_catalog():
        description = "Sandbox only, offline, program installed outside the workspace"
        if excluded:
            description += f". Still asks for: {excluded}"
        rows.append({
            "id": f"builtin-read-only-{program}",
            "effect": "allow",
            "scope": "user",
            "text": f"shell({program} *)",
            "description": description,
            "locked": True,
            "read_only_command": True,
        })
    return rows


def _text(rule: PermissionRule) -> str:
    if rule.legacy_text:
        return rule.legacy_text
    if rule.is_host_rule:
        return f"network({rule.host_text()})"
    if rule.kind == "website":
        return f"{rule.tool_name}({rule.display_target('')})"
    if rule.kind == "shell":
        return f"{rule.tool_name}({rule.subject_glob or rule.pattern})"
    if rule.kind == "tool":
        return rule.tool_name
    if rule.kind in {"file", "directory"}:
        return f"{rule.tool_name}({rule.subject_glob or rule.root or rule.pattern})"
    return rule.describe()


__all__ = ["PERMISSION_MODES", "PermissionDefaults", "PermissionDefaultsError"]
