"""Interface language lookup. Model prompts do not use this package."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ...common.errors import error_display
from ...core.paths import wright_home
from .catalog import EN, lookup
from .locale import (
    DEFAULT_LOCALE,
    SUPPORTED_LOCALES,
    activate_saved_locale,
    get_locale,
    language_label,
    normalize_locale,
    set_locale,
)


class _Safe(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def t(key: str, /, **params: object) -> str:
    """Return interface copy for the active locale. Missing keys use English."""
    template = lookup(get_locale(), key)
    if template is None:
        return key
    if not params:
        return template
    values = {name: "" if value is None else str(value) for name, value in params.items()}
    return template.format_map(_Safe(values))


def present(code: str, params: Mapping[str, object] | None = None, *, fallback: str = "") -> str:
    """Localize a stable display code. Unknown codes keep the supplied fallback."""
    if code and code in EN:
        return t(code, **dict(params or {}))
    return fallback


def queue_text(status: Mapping[str, object]) -> str:
    """What a session waits for, from its summary or a status event. Empty while it does not wait."""
    fallback = str(status.get("queue_reason") or "")
    params = {"name": status.get("queue_name") or "", "pid": status.get("queue_pid") or ""}
    return present(str(status.get("queue_code") or ""), params, fallback=fallback)


def failure_text(code: str, params: Mapping[str, object] | None = None, *, fallback: str) -> str:
    """Why something failed and what to do next, for the terminal interfaces."""
    return present(code, {**(params or {}), "env_file": wright_home() / ".env"}, fallback=fallback)


def error_text(error: BaseException) -> str:
    """``failure_text`` of an error. One without a known code keeps its own words."""
    return failure_text(*error_display(error), fallback=str(error))


def tool_error_text(result: Mapping[str, Any], *, fallback: str) -> str:
    """Why a tool call failed. ``result`` is a ``ToolResult`` in its dict form."""
    display = result.get("display")
    failure = display.get("error") if isinstance(display, dict) else None
    if isinstance(failure, dict):
        return failure_text(str(failure.get("code") or ""), failure.get("params") or {}, fallback=fallback)
    data = result.get("data")
    if not isinstance(data, dict):
        return fallback
    params = data.get("display_params")
    return present(str(data.get("display_code") or ""), params if isinstance(params, dict) else {}, fallback=fallback)


def agent_failure_text(event: Mapping[str, Any]) -> str:
    """Why a subagent failed, for the line that says so. Empty in every other state."""
    if event.get("status") not in {"failed", "timed_out"}:
        return ""
    return failure_text(
        str(event.get("error_code") or ""), event.get("error_params") or {}, fallback=str(event.get("error") or ""),
    )


def effort_options(summary: Mapping[str, Any]) -> list[tuple[str, str, str]]:
    """Value, name and hint of each effort the session's model can be set to."""
    default = summary.get("default_effort")
    hint = t("effort.hint.default_is", effort=t(f"effort.name.{default}")) if default else t("effort.hint.default")
    return [
        ("default", t("effort.name.default"), hint),
        *((level, t(f"effort.name.{level}"), t(f"effort.hint.{level}")) for level in summary["effort_levels"]),
    ]


def effort_notice(state: Mapping[str, object]) -> str:
    """What ``/effort`` answers, in the CLI and the TUI."""
    return t(
        "effort.current" if state["takes_effort"] else "effort.unsupported",
        effort=t(f"effort.name.{state['reasoning_effort']}"),
    )


def has_key(key: str) -> bool:
    return key in EN


def format_issues(issues: object) -> str:
    """Localize structured verification issues. The English message is the fallback."""
    parts: list[str] = []
    for issue in issues or ():
        if isinstance(issue, dict):
            code = str(issue.get("code") or "")
            message = str(issue.get("message") or "")
            raw_params = issue.get("params")
        else:
            code = str(getattr(issue, "code", "") or "")
            message = str(getattr(issue, "message", "") or "")
            raw_params = getattr(issue, "params", None)
        params = dict(raw_params) if isinstance(raw_params, Mapping) else {}
        key = code if code.startswith("verification.") else f"verification.{code}"
        parts.append(present(key, params, fallback=message or t("verification.unspecified")))
    if not parts:
        return t("verification.unspecified")
    return t("verification.joiner").join(parts)


__all__ = [
    "DEFAULT_LOCALE",
    "SUPPORTED_LOCALES",
    "activate_saved_locale",
    "agent_failure_text",
    "error_text",
    "failure_text",
    "format_issues",
    "get_locale",
    "has_key",
    "language_label",
    "normalize_locale",
    "present",
    "queue_text",
    "set_locale",
    "t",
    "tool_error_text",
]
