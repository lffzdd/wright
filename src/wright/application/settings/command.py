"""The ``/settings`` slash command shared by the CLI REPL and the TUI."""

from __future__ import annotations

import json
from typing import Any

from ...common.errors import coded
from ...domain.model.settings import SPECS_BY_KEY, SettingsError
from .service import SettingsService

USAGE = "/settings [all | set [--project] KEY VALUE | unset [--project] KEY]"


def run_settings_command(text: str, service: SettingsService) -> tuple[str, str, dict[str, str]]:
    """Run one ``/settings`` line. Answers with the text to show, its code and what the code is filled with."""
    words = text.strip().split()[1:]
    action, rest = words[0].lower(), words[1:]
    if action not in {"set", "unset"}:
        raise coded(SettingsError(f"Usage: {USAGE}"), "notice.settings_usage")
    scope = "user"
    if rest and rest[0] == "--project":
        scope, rest = "project", rest[1:]
    if (action == "set" and len(rest) < 2) or (action == "unset" and len(rest) != 1):
        raise coded(SettingsError(f"Usage: {USAGE}"), "notice.settings_usage")
    key = rest[0]
    if key not in SPECS_BY_KEY:
        raise coded(SettingsError(f"Unknown setting {key}; run /settings to list them"), "error.setting_unknown", key=key)
    value = " ".join(rest[1:]) if action == "set" else None
    service.update(scope, key, value)  # type: ignore[arg-type]
    view = service.describe()
    item = next(entry for entry in view["settings"] if entry["key"] == key)
    path = view["paths"][scope]
    if value is None:
        lines = [f"Removed {key} from {path}."]
    else:
        lines = [f"Saved {key} = {_show(item['user_value' if scope == 'user' else 'project_value'])} to {path}."]
    lines.append(f"Effective: {_show(item['value'])} ({_source(item)}). New sessions use it.")
    if item["env_override"]:
        lines.append(f"Note: {' / '.join(item['env'])} is set and overrides the files.")
    code = "notice.setting_removed" if value is None else "notice.setting_saved"
    return "\n".join(lines), f"{code}.env" if item["env_override"] else code, {
        "key": key, "path": path, "value": _show(item["value"]), "source": _source(item), "env": " / ".join(item["env"]),
    }


def settings_rows(view: dict[str, Any], *, every: bool) -> str:
    """One line per setting; without ``every`` only those somebody set."""
    items = [item for item in view["settings"] if every or item["source"] != "default"]
    width = max((len(item["key"]) for item in items), default=0)
    value_width = min(32, max((len(_show(item["value"])) for item in items), default=0))
    lines = [f"  {item['key']:<{width}}  {_show(item['value']):<{value_width}}  {_source(item)}" for item in items]
    lines.extend(f"! {warning}" for warning in view["warnings"])
    return "\n".join(lines)


def _source(item: dict[str, Any]) -> str:
    if item["source"] == "env":
        return f"env {' / '.join(item['env'])}"
    return str(item["source"])


def _show(value: Any) -> str:
    if value is None or value == "":
        return "(empty)"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return ",".join(str(item) for item in value) or "(empty)"
    if isinstance(value, str):
        return value
    return json.dumps(value)


__all__ = ["USAGE", "run_settings_command", "settings_rows"]
