"""A session's goal in words. Free of Rich."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ..i18n import t
from .activity import duration_text


def goal_state(goal: dict[str, Any]) -> str:
    """How it stands, in one line. ``goal`` is the application's ``goal_view``."""
    if goal["status"] == "active":
        return t("goal.state.judging" if goal.get("judging") else "goal.state.active")
    name = "usage_wait" if (goal["status"], goal["code"]) == ("waiting", "usage_limit") else goal["code"]
    return t(f"goal.state.{name}", time=_clock_time(goal.get("resume_at")))


def goal_change(goal: dict[str, Any]) -> str:
    """What to say when it stops, with the reason of the check or the provider."""
    said = goal_state(goal)
    if goal["status"] != "active":
        said = f"{said}  ·  {_progress(goal)}"
    return f"{said}\n{goal['reason']}" if goal.get("reason") and goal["code"] not in {"user", "stopped"} else said


def goal_text(goal: dict[str, Any] | None) -> str:
    """The answer to ``/goal``."""
    if goal is None:
        return t("notice.goal.none")
    lines = [goal["objective"], f"{goal_state(goal)}  ·  {_progress(goal)}"]
    if goal.get("reason"):
        lines.append(goal["reason"])
    return "\n".join(lines)


def _progress(goal: dict[str, Any]) -> str:
    turns = t("goal.turns_of", count=goal["turns"], limit=goal["max_turns"]) if goal.get("max_turns") else t("goal.turns", count=goal["turns"])
    tokens = _tokens(goal["tokens"]) + (f" / {_tokens(goal['max_tokens'])}" if goal.get("max_tokens") else "")
    return "  ·  ".join((turns, duration_text(goal["seconds"]), f"{tokens} tokens"))


def _tokens(count: int) -> str:
    return str(count) if count < 1_000 else f"{count / 1_000:.0f}k" if count < 1_000_000 else f"{count / 1_000_000:.1f}M"


def _clock_time(at: float | None) -> str:
    if at is None:
        return ""
    when = datetime.fromtimestamp(at)
    return when.strftime("%H:%M" if when.date() == datetime.now().date() else "%m-%d %H:%M")


__all__ = ["goal_change", "goal_state", "goal_text"]
