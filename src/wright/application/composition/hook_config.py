"""A hooks file, in Wright's format or that of Claude Code, as entries to register."""

from __future__ import annotations

import json
import shlex
from dataclasses import dataclass
from pathlib import Path

from ...common.errors import coded
from ...domain.model.claude_hooks import (
    CLAUDE_EVENTS,
    OTHER_CLAUDE_EVENTS,
    ClaudeHook,
    read_claude_hooks,
)
from ...domain.model.lifecycle import (
    HOOKABLE_EVENT_NAMES,
    LifecycleConfigError,
    unknown_tool_in,
)


@dataclass(frozen=True)
class HookEntry:
    event: str
    name: str
    matcher: str
    command: tuple[str, ...]
    timeout: float
    # Set when the entry is written in the format of Claude Code.
    claude: ClaudeHook | None = None


_TOOL_EVENTS = frozenset({"pre_tool_use", "permission_decision", "post_tool_use", "tool_failure"})


def _invalid(message: str, code: str, **params: object) -> LifecycleConfigError:
    return coded(LifecycleConfigError(message), code, **params)


def read_hook_config(config_path: Path) -> list[HookEntry]:
    """Parse a hooks file, in Wright's format or that of Claude Code. Raises LifecycleConfigError on anything unusable."""
    path = config_path.expanduser().resolve()
    if not path.exists():
        raise _invalid(f"hook config does not exist: {path}", "error.hooks_missing", path=path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise _invalid(
            f"cannot load hook config {path}: {exc}", "error.hooks_json",
            path=path, line=exc.lineno, column=exc.colno, reason=exc.msg,
        ) from exc
    except (OSError, UnicodeDecodeError) as exc:
        reason = getattr(exc, "strerror", None) or exc
        raise _invalid(
            f"cannot load hook config {path}: {exc}", "error.hooks_unreadable", path=path, reason=reason,
        ) from exc
    hooks = raw.get("hooks") if isinstance(raw, dict) else None
    if not isinstance(hooks, dict):
        raise _invalid("hook config requires an object field 'hooks'", "error.hooks_shape", path=path)
    entries: list[HookEntry] = []
    for event, rows in hooks.items():
        if event in OTHER_CLAUDE_EVENTS:
            continue
        if event in CLAUDE_EVENTS:
            found, unusable = read_claude_hooks({event: rows})
            if unusable:
                raise _invalid(f"hook config: {unusable[0]}", "error.hooks_claude", path=path, reason=unusable[0])
            entries.extend(claude_entry(hook, index) for index, hook in enumerate(found))
            continue
        if event not in HOOKABLE_EVENT_NAMES:
            raise _invalid(f"unknown hook event: {event}", "error.hooks_event", path=path, event=event)
        if not isinstance(rows, list):
            raise _invalid(f"hooks.{event} must be an array", "error.hooks_list", path=path, where=f"hooks.{event}")
        for index, row in enumerate(rows):
            where = f"hooks.{event}[{index}]"
            if not isinstance(row, dict):
                raise _invalid(f"{where} must be an object", "error.hooks_entry", path=path, where=where)
            command = row.get("command")
            if not isinstance(command, list) or not command or not all(isinstance(part, str) and part for part in command):
                raise _invalid(
                    f"{where}.command must be a non-empty argv array", "error.hooks_command", path=path, where=where,
                )
            try:
                timeout = float(row.get("timeout", 5))
            except (TypeError, ValueError) as exc:
                raise _invalid(
                    f"{where}.timeout must be a number", "error.hooks_timeout", path=path, where=where,
                ) from exc
            if not 0 < timeout <= 60:  # also refuses NaN
                raise _invalid(
                    f"{where}.timeout must be in (0, 60] seconds", "error.hooks_timeout", path=path, where=where,
                )
            matcher = str(row.get("matcher") or "*")
            unknown = unknown_tool_in(matcher) if event in _TOOL_EVENTS else None
            if unknown is not None:
                raise _invalid(
                    f"{where}.matcher: no tool is named {unknown}", "error.hooks_matcher", path=path, where=where, name=unknown,
                )
            entries.append(HookEntry(
                event=event,
                name=str(row.get("name") or f"{event}[{index}]")[:100],
                matcher=matcher,
                command=tuple(command),
                timeout=timeout,
            ))
    return entries


def claude_entry(hook: ClaudeHook, index: int) -> HookEntry:
    try:
        command = tuple(shlex.split(hook.line))
    except ValueError:
        command = (hook.line,)
    return HookEntry(hook.event, f"{hook.event}[{index}]", hook.matcher or "*", command, hook.timeout, hook)


__all__ = ["HookEntry", "claude_entry", "read_hook_config"]
