"""Hooks in the format of Claude Code, as plugins bring them.

This module only reads the format. What a call looks like to such a hook, and
what its answer means, is in ``infrastructure/lifecycle/claude_protocol.py``.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from .lifecycle import LifecycleEventName

# Where in Wright each event of theirs happens.
CLAUDE_EVENTS: Mapping[str, tuple[LifecycleEventName, ...]] = {
    # A summary replaces the conversation, so what a session starts with is said again.
    "SessionStart": ("session_start", "post_compact"),
    "UserPromptSubmit": ("user_prompt_submit",),
    "PreToolUse": ("pre_tool_use",),
    "PostToolUse": ("post_tool_use",),
    "PostToolUseFailure": ("tool_failure",),
    "Stop": ("agent_stop",),
    "SubagentStart": ("subagent_start",),
    "SubagentStop": ("subagent_stop",),
    "PreCompact": ("pre_compact",),
    "PostCompact": ("post_compact",),
}
# Events of theirs that Wright does not have and that guard nothing, so a file may name them.
OTHER_CLAUDE_EVENTS = frozenset({
    "ConfigChange", "CwdChanged", "Elicitation", "ElicitationResult", "FileChanged", "InstructionsLoaded", "Notification",
    "PermissionDenied", "PermissionRequest", "SessionEnd", "Setup", "StopFailure", "TaskCompleted", "TaskCreated", "TeammateIdle",
    "WorktreeCreate", "WorktreeRemove",
})
_TOOL_EVENTS = frozenset({"PreToolUse", "PostToolUse", "PostToolUseFailure"})
_WITHOUT_MATCHER = frozenset({"UserPromptSubmit", "Stop"})
_DEFAULT_SECONDS = 600.0
_LIST = re.compile(r"[\w\-|, ]+", re.ASCII)
_CONDITION = re.compile(r"([\w*-]+)(?:\((.*)\))?", re.DOTALL)
# Where a new command may begin inside a command line.
_COMMAND_START = re.compile(r"&&|\|\||[;|&\n(){}`]")
_ASSIGNMENT = re.compile(r"^(?:\s*[A-Za-z_]\w*=\S*\s+)+")


@dataclass(frozen=True)
class ClaudeHook:
    event: str
    command: str
    # With arguments the command is a program; without, a line for the shell.
    args: tuple[str, ...] | None = None
    matcher: str = ""
    shell: str = "bash"
    # The same line for a Windows computer that has no bash.
    powershell: str = ""
    timeout: float = _DEFAULT_SECONDS
    # Nobody waits for it. With ``wakes``, exit code 2 brings its message to the agent.
    background: bool = False
    wakes: bool = False
    condition: str = ""
    blocks_on_failure: bool = False

    @property
    def line(self) -> str:
        return self.command if self.args is None else shlex.join((self.command, *self.args))

    def matching_name(self, names: Iterable[str]) -> str | None:
        """The first of the names one thing goes by that the matcher covers."""
        return next((name for name in names if self._covers(name)), None)

    def _covers(self, name: str) -> bool:
        if self.event in _WITHOUT_MATCHER or self.matcher in {"", "*"}:
            return True
        if _LIST.fullmatch(self.matcher):
            return name in {item.strip() for item in re.split(r"[|,]", self.matcher)}
        return re.search(self.matcher, name) is not None

    def condition_holds(self, names: Iterable[str], subjects: Iterable[str]) -> bool:
        """Whether the ``if`` rule covers a call. A doubt runs the hook: it can still look for itself."""
        if not self.condition:
            return True
        found = _CONDITION.fullmatch(self.condition.strip())
        if found is None:
            return True
        if not any(_glob(found[1]).fullmatch(name) for name in names):
            return False
        pattern = (found[2] or "").strip()
        if pattern in {"", "*"}:
            return True
        if pattern.endswith(":*"):
            pattern = f"{pattern[:-2]} *"
        rule = _glob(pattern)
        return any(rule.fullmatch(text) or (pattern.endswith(" *") and text == pattern[:-2]) for text in subjects)


def command_subjects(command: str) -> list[str]:
    """A command line, and each command in it, for the ``if`` rule of a hook."""
    parts = (_ASSIGNMENT.sub("", part).strip() for part in _COMMAND_START.split(command))
    return [command.strip(), *(part for part in parts if part)]


def read_claude_hooks(events: Any) -> tuple[list[ClaudeHook], list[str]]:
    """The hooks of an event map that can run here, and what cannot, in words for the person."""
    if not isinstance(events, Mapping):
        return [], ["the hooks must be an object with one list for each event"]
    hooks: list[ClaudeHook] = []
    left_out: list[str] = []
    for event, groups in events.items():
        if not isinstance(groups, list):
            left_out.append(f"{event}: must be a list")
            continue
        if event not in CLAUDE_EVENTS:
            if groups:
                left_out.append(f"{event}: Wright has no such event")
            continue
        for group in groups:
            handlers = group.get("hooks") if isinstance(group, Mapping) else None
            if not isinstance(handlers, list):
                left_out.append(f"{event}: an entry has no list of hooks")
                continue
            for handler in handlers:
                try:
                    hooks.append(_read(event, str(group.get("matcher") or ""), handler))
                except ValueError as exc:
                    left_out.append(f"{event}: {exc}")
    return hooks, list(dict.fromkeys(left_out))


def _read(event: str, matcher: str, handler: Any) -> ClaudeHook:
    if not isinstance(handler, Mapping):
        raise ValueError("a hook must be an object")  # noqa: TRY004
    kind = handler.get("type")
    if kind != "command":
        raise ValueError(f"hooks of type {kind!r} do not run in Wright")
    command, args = handler.get("command"), handler.get("args")
    if not isinstance(command, str) or not command.strip():
        raise ValueError("a hook has no command")
    if args is not None and (not isinstance(args, list) or not all(isinstance(item, str) for item in args)):
        raise ValueError("args must be a list of text")
    if not _LIST.fullmatch(matcher or "*") and matcher != "*":
        try:
            re.compile(matcher)
        except re.error as exc:
            raise ValueError(f"the matcher {matcher!r} cannot be read: {exc}") from exc
    condition = str(handler.get("if") or "")
    if condition and event not in _TOOL_EVENTS:
        raise ValueError("a hook with “if” never runs for this event")
    timeout = handler.get("timeout", 30 if event == "UserPromptSubmit" else _DEFAULT_SECONDS)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 < timeout < float("inf"):
        raise ValueError("timeout must be a number of seconds above 0")
    wakes = handler.get("asyncRewake") is True
    return ClaudeHook(
        event=event, command=command, args=tuple(args) if args is not None else None, matcher=matcher,
        shell=str(handler.get("shell") or "bash"), powershell=str(handler.get("powershell") or ""), timeout=float(timeout),
        background=wakes or handler.get("async") is True, wakes=wakes, condition=condition,
        blocks_on_failure=handler.get("onFailure") == "block",
    )


def _glob(pattern: str) -> re.Pattern[str]:
    return re.compile(".*".join(map(re.escape, re.split(r"\*+", pattern))), re.DOTALL)


__all__ = ["CLAUDE_EVENTS", "OTHER_CLAUDE_EVENTS", "ClaudeHook", "command_subjects", "read_claude_hooks"]
