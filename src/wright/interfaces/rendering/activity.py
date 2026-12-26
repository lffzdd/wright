"""What the terminal interfaces say while Wright works and when a turn ends."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from ..i18n import t

FRAME_SECONDS = 0.1
_PLAN_TITLE = 32
_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def duration_text(seconds: float) -> str:
    minutes, rest = divmod(int(max(0.0, seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m {rest:02d}s" if minutes else f"{rest}s"


def tokens_text(tokens: int) -> str:
    return t("turn.usage", tokens=f"{tokens / 1_000:.1f}k" if tokens >= 1_000 else str(tokens))


def usage_line(tokens: int, seconds: float | None = None) -> str:
    """What stands at the end of a turn."""
    used = tokens_text(tokens)
    return used if seconds is None else f"{duration_text(seconds)}  ·  {used}"


def plan_progress(brief: Any) -> str:
    """The plan in a few words, for a header. ``brief`` is the application's ``plan_brief``."""
    if not isinstance(brief, dict) or not brief.get("total"):
        return ""
    said = t("tui.status.plan", done=brief.get("done", 0), total=brief["total"])
    current = " ".join(str(brief.get("current") or "").split())
    if len(current) > _PLAN_TITLE:
        current = current[: _PLAN_TITLE - 1] + "…"
    return f"{said} · {current}" if current else said


def activity_line(doing: str, started: float | None, now: float) -> str:
    return f"{doing}  ·  {duration_text(now - started)}" if started is not None else doing


def spinner(now: float) -> str:
    return _FRAMES[int(now / FRAME_SECONDS) % len(_FRAMES)]


def started_at(value: str) -> float | None:
    """The monotonic time of a wall-clock one, which may come from another process."""
    try:
        started = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    return time.monotonic() - max(0.0, (datetime.now(timezone.utc) - started).total_seconds())


def wake_text(wake: dict[str, Any]) -> str:
    """Why Wright went on by itself."""
    label = t(f"turn.wake.{wake.get('name') or 'other'}")
    return f"{label}: {wake['text']}" if wake.get("text") else label
