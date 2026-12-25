"""Lifecycle facts and hook decisions.

File traces and subprocess hooks are infrastructure. This module is the
contract both the orchestrator and those adapters share.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from typing import Any, Literal, Protocol
from uuid import uuid4

from .tool_names import BUILTIN_TOOL_NAMES, LEGACY_TOOL_NAMES, legacy_tool_names

LifecycleEventName = Literal[
    "session_start",
    "runtime_event",
    "user_prompt_submit",
    "agent_start",
    "agent_stop",
    "llm_start",
    "llm_end",
    "llm_error",
    "pre_tool_use",
    "permission_decision",
    "post_tool_use",
    "tool_failure",
    "subagent_start",
    "subagent_stop",
    "pre_compact",
    "post_compact",
    "hook_result",
    "hook_error",
]

LIFECYCLE_EVENT_NAMES = frozenset(
    {
        "session_start",
        "runtime_event",
        "user_prompt_submit",
        "agent_start",
        "agent_stop",
        "llm_start",
        "llm_end",
        "llm_error",
        "pre_tool_use",
        "permission_decision",
        "post_tool_use",
        "tool_failure",
        "subagent_start",
        "subagent_stop",
        "pre_compact",
        "post_compact",
        "hook_result",
        "hook_error",
    }
)
HOOKABLE_EVENT_NAMES = LIFECYCLE_EVENT_NAMES - {"hook_result", "hook_error"}

BLOCKING_EVENTS = frozenset({"user_prompt_submit", "pre_tool_use", "agent_stop", "subagent_stop"})


# Of one hook; what several say is kept side by side.
MAX_HOOK_CONTEXT = 8_000


class LifecycleConfigError(ValueError):
    pass


class HookExecutionError(RuntimeError):
    pass


@dataclass(frozen=True)
class HookDecision:
    decision: Literal["allow", "deny"] = "allow"
    reason: str = ""
    updated_input: dict[str, Any] | None = None
    additional_context: str = ""
    # For a tool call that may run: whether the hook answers the question of
    # approval itself, or wants the person asked. Deny and ask rules still hold.
    permission: Literal["", "allow", "ask"] = ""
    # For the person, not for the model.
    notice: str = ""
    # The turn ends here, with ``reason``.
    stop: bool = False

    @classmethod
    def from_value(cls, value: Any) -> HookDecision:
        if value is None:
            return cls()
        if isinstance(value, cls):
            return value
        if not isinstance(value, Mapping):
            raise HookExecutionError("hook output must be a JSON object")
        decision = value.get("decision", "allow")
        if decision not in {"allow", "deny"}:
            raise HookExecutionError("hook decision must be 'allow' or 'deny'")
        updated_input = value.get("updated_input")
        if updated_input is not None and not isinstance(updated_input, dict):
            raise HookExecutionError("hook updated_input must be an object")
        return cls(
            decision=decision,
            reason=str(value.get("reason") or "")[:2_000],
            updated_input=dict(updated_input) if updated_input is not None else None,
            additional_context=str(value.get("additional_context") or "")[:MAX_HOOK_CONTEXT],
        )


@dataclass(frozen=True)
class HookLater:
    """A hook that goes on beside the work. ``finish`` waits for what it says in the end."""

    finish: Callable[[], HookDecision]


@dataclass(frozen=True)
class LifecycleEvent:
    event: LifecycleEventName
    session_id: str
    sequence: int
    timestamp: float
    payload: dict[str, Any]
    agent_task_id: str | None = None
    root_turn_id: str = ""
    event_id: str = field(default_factory=lambda: uuid4().hex)
    schema_version: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "event_id": self.event_id,
            "sequence": self.sequence,
            "timestamp": self.timestamp,
            "event": self.event,
            "session_id": self.session_id,
            "agent_task_id": self.agent_task_id,
            "root_turn_id": self.root_turn_id,
            "payload": _bounded_value(self.payload),
        }


def matcher_patterns(matcher: str) -> tuple[str, ...]:
    """The name patterns of a matcher: ``edit|write`` covers both."""
    return tuple(filter(None, map(str.strip, matcher.split("|"))))


def unknown_tool_in(matcher: str) -> str | None:
    """The first part of a matcher that no tool can have as its name: a hook for it would never run."""
    known = (*BUILTIN_TOOL_NAMES, *LEGACY_TOOL_NAMES)
    return next((
        pattern for pattern in matcher_patterns(matcher)
        if not pattern.startswith(("mcp", "*", "?", "[")) and not any(fnmatchcase(name, pattern) for name in known)
    ), None)


HookCallback = Callable[[LifecycleEvent], HookDecision | Mapping[str, Any] | None]


@dataclass(frozen=True)
class HookRegistration:
    event: LifecycleEventName
    callback: HookCallback
    matcher: str = "*"
    name: str = "hook"
    # Replaces ``matcher`` for hooks with rules of their own.
    wants: Callable[[str, Mapping[str, Any]], bool] | None = None
    # A hook that fails stops the tool call it was to judge.
    fail_closed: bool = True
    # ``wait``: runs beside the work, and the next model request waits for it.
    # ``background``: nobody waits. ``wake``: the same, but a denial starts a turn with what it says.
    run: Literal["inline", "wait", "background", "wake"] = "inline"

    def matches(self, payload: Mapping[str, Any]) -> bool:
        if self.wants is not None:
            return self.wants(self.event, payload)
        subject = str(payload.get("tool_name") or payload.get("agent_type") or "")
        # An event about no tool or agent has nothing to compare: a matcher there must not silence the hook.
        if self.matcher == "*" or not subject:
            return True
        # A matcher written for a tool's legacy name (``execute_command``,
        # ``*_file``) keeps firing. A blocking hook must not silently lapse.
        return any(
            fnmatchcase(name, pattern)
            for name in (subject, *legacy_tool_names(subject))
            for pattern in matcher_patterns(self.matcher)
        )


class TraceSink(Protocol):
    """Append-only lifecycle fact log."""

    def append(self, event: LifecycleEvent) -> None: ...

    def last_sequence(self) -> int: ...


def _join_context(left: str, right: str) -> str:
    if not right:
        return left
    return f"{left}\n{right}".strip()


def _bounded_value(value: Any, *, depth: int = 0) -> Any:
    if depth >= 6:
        return "[trace depth limit]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value if len(value) <= 8_000 else value[:8_000] + "[truncated]"
    if isinstance(value, Mapping):
        bounded = {}
        for key, item in list(value.items())[:100]:
            name = str(key)[:200]
            if any(
                marker in name.lower()
                for marker in (
                    "api_key",
                    "apikey",
                    "password",
                    "passwd",
                    "secret",
                    "authorization",
                    "cookie",
                    "access_token",
                    "refresh_token",
                )
            ):
                bounded[name] = "[redacted]"
            else:
                bounded[name] = _bounded_value(item, depth=depth + 1)
        return bounded
    if isinstance(value, (list, tuple)):
        return [_bounded_value(item, depth=depth + 1) for item in value[:100]]
    if hasattr(value, "to_dict"):
        try:
            return _bounded_value(value.to_dict(), depth=depth + 1)
        except Exception:  # 脱敏失败则退回 repr
            pass
    return repr(value)[:2_000]
