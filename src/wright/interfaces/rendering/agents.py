"""How the terminals show a delegated agent: one entry that is kept up to date, not a line per event."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..i18n import agent_failure_text, t
from .activity import duration_text, tokens_text

_TITLE_WIDTH = 60
ENDED = frozenset({"completed", "failed", "cancelled", "timed_out"})


class AgentProgress:
    """The latest report of each agent, joined with the call it is making."""

    def __init__(self) -> None:
        self._latest: dict[str, dict[str, Any]] = {}

    def reported(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        task_id = str(payload.get("task_id") or "")
        known = self._latest.get(task_id, {})
        event = {**payload, "doing": "" if payload.get("status") in ENDED else known.get("doing", "")}
        self._latest[task_id] = event
        return event

    def merged(self, payload: Mapping[str, Any]) -> bool:
        """Whether this only says that its changes came in, after its end was shown."""
        known = self._latest.get(str(payload.get("task_id") or ""), {})
        return known.get("status") in ENDED and all(payload.get(key) == known.get(key) for key in ("status", "rounds"))

    def calls(self, task_id: str, doing: str) -> dict[str, Any] | None:
        """The agent's entry with the call it just began; None for an agent that was never reported."""
        known = self._latest.get(task_id)
        if known is None or known.get("status") in ENDED:
            return None
        self._latest[task_id] = {**known, "doing": doing}
        return self._latest[task_id]


def agent_title(event: Mapping[str, Any]) -> str:
    title = " ".join(str(event.get("title") or event.get("task") or "").split())
    return title if len(title) <= _TITLE_WIDTH else f"{title[:_TITLE_WIDTH - 1]}…"


def agent_state(event: Mapping[str, Any]) -> str:
    """Its state in the words of a tool call, for the icon and the color."""
    status = event.get("status")
    if status == "completed":
        return "done"
    return "error" if status in ENDED else "running"


def agent_facts(event: Mapping[str, Any]) -> str:
    """Where it stands: what it is doing now, or how it ended and what it took."""
    status = str(event.get("status") or "running")
    parts = [t(f"agent.status.{status}")]
    if steps := event.get("steps"):
        parts.append(t("agent.step" if steps == 1 else "agent.steps", count=steps))
    if status in ENDED:
        if (seconds := _seconds(event)) is not None:
            parts.append(duration_text(seconds))
        if used := event.get("usage"):
            parts.append(tokens_text(used))
    elif event.get("doing"):
        parts.append(str(event["doing"]))
    return " · ".join(parts)


def agent_line(event: Mapping[str, Any]) -> str:
    title = agent_title(event)
    return " · ".join(part for part in (t("agent.name"), title, agent_facts(event)) if part)


def agent_reason(event: Mapping[str, Any]) -> str:
    return agent_failure_text(dict(event)) or ""


def _seconds(event: Mapping[str, Any]) -> float | None:
    begun, ended = event.get("started_at"), event.get("ended_at")
    return ended - begun if isinstance(begun, (int, float)) and isinstance(ended, (int, float)) else None


__all__ = ["ENDED", "AgentProgress", "agent_facts", "agent_line", "agent_reason", "agent_state", "agent_title"]
