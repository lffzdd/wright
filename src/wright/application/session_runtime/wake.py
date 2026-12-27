"""What made Wright go on by itself, in the words every interface shows."""

from __future__ import annotations

import json
from typing import Any

WAKE_SOURCE = "runtime_event"
_MAX_TEXT = 200


def wake_fields(event: Any) -> dict[str, str]:
    """``name`` says what woke the agent (``turn.wake.<name>`` explains it), ``text`` which one it was."""
    event = event if isinstance(event, dict) else {}
    kind = event.get("type")
    name, text = "other", ""
    if kind == "task_notification":
        task = event.get("task") if isinstance(event.get("task"), dict) else {}
        name, text = "agent" if task.get("object") == "agent" else "command", task.get("description")
    elif kind == "loop_due":
        loop = event.get("loop") if isinstance(event.get("loop"), dict) else {}
        name, text = "loop", loop.get("name") or loop.get("prompt")
    elif kind == "goal_continues":
        goal = event.get("goal") if isinstance(event.get("goal"), dict) else {}
        name, text = "goal", goal.get("missing")
    elif kind == "hook_feedback":
        name = "hook"
    words = " ".join(str(text or "").split())
    return {"name": name, "text": words if len(words) <= _MAX_TEXT else words[:_MAX_TEXT - 1] + "…"}


def saved_wake_fields(content: Any) -> dict[str, str]:
    """The same for the message the agent was woken with, as the session keeps it."""
    try:
        event = json.loads(content)["runtime_event"]
    except (KeyError, TypeError, ValueError):
        event = None
    return wake_fields(event)


__all__ = ["WAKE_SOURCE", "saved_wake_fields", "wake_fields"]
