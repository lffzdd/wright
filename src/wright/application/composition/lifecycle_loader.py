"""Load an explicit hook config and connect it to a lifecycle manager."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from ...common.errors import error_display
from ...core.paths import hook_transcript_path
from ...core.paths import trace_dir as project_trace_dir
from ...core.variables import expand
from ...domain.model.claude_hooks import CLAUDE_EVENTS, ClaudeHook
from ...domain.model.lifecycle import HookRegistration, LifecycleConfigError
from ...domain.model.mcp import mask_mcp_args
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
from .hook_config import HookEntry, read_hook_config
from .project_hooks import ProjectHooks


def describe_hooks(
    setting: str, option: Path | None = None, sessions: Iterable[tuple[HookEntry, ...]] = (),
) -> dict[str, Any]:
    """The hooks file as it is on disk now, for the Settings page. Reading it runs and registers nothing.

    ``option`` is ``--hooks-config``, which wins over the ``hooks.config`` ``setting``.
    ``sessions`` are the hooks each open session loaded when it was opened; those stay
    in effect there, so a difference is counted, not applied.
    """
    path = hooks_path(setting, option)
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
    files = ConfigFiles({"hooks": hooks_path(setting, option)}, SystemFileOpener())
    return files.open_existing("hooks", suffix=".json")


def hook_runs(project_root: Path | None) -> dict[str, Any]:
    """What hooks did lately in this project's sessions, newest first, from their traces."""
    return {"runs": recent_hook_runs(project_trace_dir(project_root)) if project_root is not None else []}


def hooks_path(setting: str, option: Path | None = None) -> Path | None:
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
    project: ProjectHooks | None = None,
    permission_mode: Callable[[], str] = lambda: "default",
    cancelled: Callable[[], bool] = lambda: False,
) -> LifecycleManager:
    """Create tracing and load the hooks of the explicitly selected file, the installed plugins and, once approved, the project."""
    workspace = workspace_dir.resolve()
    traces = (trace_dir or (workspace / ".wright_traces")).resolve()
    manager = LifecycleManager(
        session_id,
        TraceRecorder(traces / f"{session_id}.jsonl"),
    )
    surroundings: HookSession | None = None

    def own(hook: HookEntry, name: str, variables: dict[str, str]) -> list[HookRegistration]:
        return [HookRegistration(
            event=hook.event,
            callback=CommandHook(expand(list(hook.command), variables), cwd=workspace, timeout=hook.timeout, environment=variables),
            matcher=hook.matcher,
            name=name,
        )]

    def claude(hook: ClaudeHook, name: str, owner: str = "", variables: dict[str, str] | None = None) -> list[HookRegistration]:
        nonlocal surroundings
        if surroundings is None:
            transcript = ClaudeTranscript(
                hook_transcript_path(session_id), session_id, lambda: session.message_records if session is not None else (),
            )
            manager.when_closed(transcript.delete)
            surroundings = HookSession(workspace, session.get_cwd if session is not None else lambda: workspace, permission_mode, transcript)
        return _claude_registrations(manager, hook, name, owner, variables or {}, surroundings, cancelled)

    def of_file(hooks: Iterable[HookEntry]) -> list[HookRegistration]:
        return [
            registration for hook in hooks
            for registration in (claude(hook.claude, hook.name) if hook.claude is not None else own(hook, hook.name, {}))
        ]

    if config_path is not None:
        manager.loaded_hooks = tuple(read_hook_config(config_path))
        manager.register(*of_file(manager.loaded_hooks))
    for plugin, contents in plugins.hooks() if plugins is not None else ():
        variables = plugin_variables(plugin.root, plugin_data_dir(plugin.name))
        for hook in read_hook_config(contents.hooks_file) if contents.hooks_file is not None else ():
            manager.register(*own(hook, f"{plugin.name}:{hook.name}", variables))
        for claude_hook in contents.claude_hooks:
            manager.register(*claude(claude_hook, f"{plugin.name}:{claude_hook.event}", plugin.name, variables))
    if project is not None:
        running: list[HookRegistration] = []

        def switch(on: bool, *, at_start: bool = False) -> None:
            if on == bool(running):
                return
            if on:
                running.extend(of_file(project.entries))
                manager.register(*running)
                if not at_start:
                    # The session began without them, so they have not said what it starts with.
                    manager.emit("session_start", {"resumed": False, "workspace_dir": str(workspace)}, only=running)
            else:
                manager.unregister(*running)
                running.clear()

        switch(project.status == "approved", at_start=True)
        project.switch = switch
    return manager


def _claude_registrations(
    manager: LifecycleManager, hook: ClaudeHook, name: str, plugin: str, variables: dict[str, str], session: HookSession,
    cancelled: Callable[[], bool],
) -> list[HookRegistration]:
    def stopped() -> bool:
        # What runs beside the turn goes on when only the turn is stopped.
        return manager.is_closed() or (not hook.background and hook.event != "SessionStart" and cancelled())

    callback = ClaudeCommandHook(
        hook, session, plugin=plugin, variables=variables, data_dir=plugin_data_dir(plugin) if plugin else None, cancelled=stopped,
        closed=manager.is_closed,
    )
    return [
        HookRegistration(
            event=event, callback=callback, name=name, wants=callback.wants, fail_closed=hook.blocks_on_failure,
            # A session opens at once, and its first model request waits for what these say.
            run="wake" if hook.wakes else "background" if hook.background else "wait" if hook.event == "SessionStart" else "inline",
        )
        for event in CLAUDE_EVENTS[hook.event]
    ]
