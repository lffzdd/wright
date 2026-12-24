"""Load an explicit hook config and connect it to a lifecycle manager."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...common.errors import coded, error_display
from ...core.paths import hook_transcript_path
from ...core.paths import trace_dir as project_trace_dir
from ...core.variables import expand
from ...domain.model.claude_hooks import CLAUDE_EVENTS, ClaudeHook
from ...domain.model.lifecycle import (
    HOOKABLE_EVENT_NAMES,
    HookRegistration,
    LifecycleConfigError,
)
from ...domain.model.mcp import mask_mcp_args
from ...domain.model.plugin import InstalledPlugin
from ...domain.model.session import Session
from ...infrastructure.lifecycle import (
    ClaudeCommandHook,
    ClaudeTranscript,
    CommandHook,
    HookSession,
    TraceRecorder,
    recent_hook_runs,
)
from ...infrastructure.runtime.file_opener import SystemFileOpener
from ...infrastructure.storage.plugin_files import plugin_variables
from ...infrastructure.storage.plugins import PluginLibrary, plugin_data_dir
from ..lifecycle.manager import LifecycleManager
from ..settings.config_files import ConfigFiles


@dataclass(frozen=True)
class HookEntry:
    event: str
    name: str
    matcher: str
    command: tuple[str, ...]
    timeout: float


def _invalid(message: str, code: str, **params: object) -> LifecycleConfigError:
    return coded(LifecycleConfigError(message), code, **params)


def read_hook_config(config_path: Path) -> list[HookEntry]:
    """Parse a hooks file. Raises LifecycleConfigError on anything unusable."""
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
            entries.append(HookEntry(
                event=event,
                name=str(row.get("name") or f"{event}[{index}]")[:100],
                matcher=str(row.get("matcher") or "*"),
                command=tuple(command),
                timeout=timeout,
            ))
    return entries


def describe_hooks(
    setting: str, option: Path | None = None, sessions: Iterable[tuple[HookEntry, ...]] = (),
) -> dict[str, Any]:
    """The hooks file as it is on disk now, for the Settings page. Reading it runs and registers nothing.

    ``option`` is ``--hooks-config``, which wins over the ``hooks.config`` ``setting``.
    ``sessions`` are the hooks each open session loaded when it was opened; those stay
    in effect there, so a difference is counted, not applied.
    """
    path = _hooks_path(setting, option)
    loaded = list(sessions)
    view: dict[str, Any] = {
        "path": str(path or ""), "from_option": option is not None, "hooks": [], "error": None,
        "open_sessions": len(loaded), "outdated_sessions": 0,
    }
    try:
        entries = read_hook_config(path) if path is not None else []
    except LifecycleConfigError as exc:
        code, params = error_display(exc)
        return {**view, "error": str(exc), "code": code, "params": params}
    return {
        **view,
        "outdated_sessions": sum(hooks != tuple(entries) for hooks in loaded),
        "hooks": [
            {"event": item.event, "name": item.name, "matcher": item.matcher,
             "command": mask_mcp_args(item.command), "timeout": item.timeout}
            for item in entries
        ],
    }


def open_hooks_file(setting: str, option: Path | None = None) -> dict[str, Any]:
    """Open the configured hooks file in the desktop's text editor. The caller names no path."""
    files = ConfigFiles({"hooks": _hooks_path(setting, option)}, SystemFileOpener())
    return files.open_existing("hooks", suffix=".json")


def hook_runs(project_root: Path | None) -> dict[str, Any]:
    """What hooks did lately in this project's sessions, newest first, from their traces."""
    return {"runs": recent_hook_runs(project_trace_dir(project_root)) if project_root is not None else []}


def _hooks_path(setting: str, option: Path | None) -> Path | None:
    path = option if option is not None else Path(setting) if setting else None
    return path.expanduser().resolve() if path is not None else None


def load_lifecycle_manager(
    workspace_dir: Path,
    session_id: str,
    *,
    config_path: Path | None = None,
    trace_dir: Path | None = None,
    plugins: PluginLibrary | None = None,
    session: Session | None = None,
    permission_mode: Callable[[], str] = lambda: "default",
    cancelled: Callable[[], bool] = lambda: False,
) -> LifecycleManager:
    """Create tracing and load the hooks of the explicitly selected file and of the installed plugins."""
    workspace = workspace_dir.resolve()
    traces = (trace_dir or (workspace / ".wright_traces")).resolve()
    manager = LifecycleManager(
        session_id,
        TraceRecorder(traces / f"{session_id}.jsonl"),
    )
    def register(hook: HookEntry, name: str, variables: dict[str, str]) -> None:
        manager.register(
            HookRegistration(
                event=hook.event,
                callback=CommandHook(expand(list(hook.command), variables), cwd=workspace, timeout=hook.timeout, environment=variables),
                matcher=hook.matcher,
                name=name,
            )
        )

    if config_path is not None:
        manager.loaded_hooks = tuple(read_hook_config(config_path))
        for hook in manager.loaded_hooks:
            register(hook, hook.name, {})
    surroundings: HookSession | None = None
    for plugin, contents in plugins.hooks() if plugins is not None else ():
        variables = plugin_variables(plugin.root, plugin_data_dir(plugin.name))
        for hook in read_hook_config(contents.hooks_file) if contents.hooks_file is not None else ():
            register(hook, f"{plugin.name}:{hook.name}", variables)
        if contents.claude_hooks and surroundings is None:
            transcript = ClaudeTranscript(
                hook_transcript_path(session_id), session_id, lambda: session.message_records if session is not None else (),
            )
            manager.when_closed(transcript.delete)
            surroundings = HookSession(workspace, session.get_cwd if session is not None else lambda: workspace, permission_mode, transcript)
        for claude_hook in contents.claude_hooks:
            assert surroundings is not None
            _register_claude_hook(manager, claude_hook, plugin, variables, surroundings, cancelled)
    return manager


def _register_claude_hook(
    manager: LifecycleManager, hook: ClaudeHook, plugin: InstalledPlugin, variables: dict[str, str], session: HookSession,
    cancelled: Callable[[], bool],
) -> None:
    def stopped() -> bool:
        # What runs beside the turn goes on when only the turn is stopped.
        return manager.is_closed() or (not hook.background and hook.event != "SessionStart" and cancelled())

    callback = ClaudeCommandHook(
        hook, session, plugin=plugin.name, variables=variables, data_dir=plugin_data_dir(plugin.name), cancelled=stopped,
        closed=manager.is_closed,
    )
    for event in CLAUDE_EVENTS[hook.event]:
        manager.register(HookRegistration(
            event=event, callback=callback, name=f"{plugin.name}:{hook.event}", wants=callback.wants, fail_closed=hook.blocks_on_failure,
            # A session opens at once, and its first model request waits for what these say.
            run="wake" if hook.wakes else "background" if hook.background else "wait" if hook.event == "SessionStart" else "inline",
        ))
