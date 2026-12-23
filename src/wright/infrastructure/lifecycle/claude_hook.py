"""Run a command hook that was written for Claude Code."""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from ...domain.model.claude_hooks import ClaudeHook
from ...domain.model.lifecycle import (
    HookDecision,
    HookExecutionError,
    HookLater,
    LifecycleEvent,
)
from ..publishing.process import Completed
from ..storage.plugin_files import expand
from .claude_protocol import (
    ClaudeCall,
    claude_call,
    happens,
    hook_input,
    read_answer,
    targets,
    wright_arguments,
)
from .claude_transcript import ClaudeTranscript
from .hook_process import HookProcess

_TOOL_EVENTS = frozenset({"pre_tool_use", "post_tool_use", "tool_failure"})


@dataclass(frozen=True)
class HookSession:
    """What a hook may know about the session it runs in."""

    project: Path
    cwd: Callable[[], Path]
    permission_mode: Callable[[], str]
    transcript: ClaudeTranscript


class ClaudeCommandHook:
    def __init__(
        self, hook: ClaudeHook, session: HookSession, *, plugin: str = "", variables: Mapping[str, str] | None = None,
        data_dir: Path | None = None, cancelled: Callable[[], bool] = lambda: False,
        closed: Callable[[], bool] = lambda: False,
    ) -> None:
        self.hook = hook
        self._session = session
        self._plugin = plugin
        self._variables = {**(variables or {}), "CLAUDE_PROJECT_DIR": str(session.project)}
        self._data_dir = data_dir
        self._cancelled = cancelled
        self._closed = closed

    def wants(self, event: str, payload: Mapping[str, Any]) -> bool:
        if not happens(self.hook, event, payload):
            return False
        call = self._call(event, payload)
        if self.hook.matching_name(targets(self.hook, event, payload, call)) is None:
            return False
        return call is None or self.hook.condition_holds(call.names, call.subjects)

    def __call__(self, event: LifecycleEvent) -> HookDecision | HookLater:
        call = self._call(event.event, event.payload)
        name = self.hook.matching_name(targets(self.hook, event.event, event.payload, call)) or ""
        cwd = self._cwd()
        told = hook_input(self.hook, event, call, name, {
            "cwd": str(cwd), "permission_mode": self._session.permission_mode(),
            "transcript_path": str(self._session.transcript.update()),
        })
        if self._data_dir is not None:
            self._data_dir.mkdir(parents=True, exist_ok=True)
        process = HookProcess(
            self._program(), env={**os.environ, **self._variables}, cwd=cwd,
            stdin=json.dumps(told, ensure_ascii=False, default=repr), timeout=self.hook.timeout,
        )
        done = process.wait(self._cancelled, may_detach=not self.hook.background)
        if done is not None:
            return self._decision(event, call, done)

        def later() -> HookDecision:
            finished = process.wait(self._closed)
            assert finished is not None
            # The first line that is an answer counts; anything else is output of the work.
            answers = [line for line in finished.out.splitlines() if line.startswith("{")]
            return self._decision(event, None, replace(finished, out=answers[0] if answers else ""))

        return HookLater(later)

    def _decision(self, event: LifecycleEvent, call: ClaudeCall | None, done: Completed) -> HookDecision:
        decision = read_answer(self.hook, done.code, done.out, done.err)
        if decision.updated_input is None or call is None:
            return decision
        return replace(decision, updated_input=wright_arguments(
            str(event.payload.get("tool_name")), event.payload.get("arguments") or {}, call.arguments, decision.updated_input,
        ))

    def _call(self, event: str, payload: Mapping[str, Any]) -> ClaudeCall | None:
        if event not in _TOOL_EVENTS:
            return None
        return claude_call(str(payload.get("tool_name")), payload.get("arguments") or {}, self._cwd(), self._plugin)

    def _cwd(self) -> Path:
        cwd = self._session.cwd()
        return cwd if cwd.is_dir() else self._session.project

    def _program(self) -> list[str]:
        hook = self.hook
        if hook.args is not None:
            return expand([hook.command, *hook.args], self._variables)
        if hook.shell != "powershell":
            # The shell fills in the variables itself, so a path with spaces or quotes stays whole.
            shell = "/bin/sh" if os.name != "nt" else _git_bash()
            if shell is not None:
                return [shell, "-c", hook.command]
        shell = shutil.which("pwsh") or shutil.which("powershell")
        if shell is None:
            raise HookExecutionError("this hook needs PowerShell, which is not installed")
        return [shell, "-NoProfile", "-NonInteractive", "-Command", expand(hook.powershell or hook.command, self._variables)]


def _git_bash() -> str | None:
    """The bash of Git for Windows. The one in System32 starts a Linux machine instead."""
    git = shutil.which("git")
    for folder in Path(git).resolve().parents if git else ():
        if (bash := folder / "bin" / "bash.exe").is_file():
            return str(bash)
    return None


__all__ = ["ClaudeCommandHook", "HookSession"]
