"""The plan of the agent, above the message box while it works. Like the todos of Grok Build."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from textual.content import Content
from textual.widgets import Static

from ..i18n import t
from .styles import GRAY, GREEN, RED, TEXT, YELLOW

_SHOWN = 7
_MARKS = {
    "in_progress": ("▶", YELLOW, f"bold {TEXT}"),
    "completed": ("✓", GREEN, GRAY),
    "blocked": ("!", RED, TEXT),
    "cancelled": ("✗", RED, f"{GRAY} strike"),
    "skipped": ("-", GRAY, GRAY),
}
_OVER = {"completed", "cancelled", "skipped"}


class PlanPane(Static):
    def __init__(self) -> None:
        super().__init__("", id="plan", markup=False)
        self.display = False
        self._steps: list[dict[str, Any]] = []
        self._wanted: bool | None = None  # what the reader asked for with the key
        self._drawn: Any = None

    def follow(self, steps: Sequence[dict[str, Any]], *, idle: bool) -> None:
        steps = [step for step in steps if isinstance(step, dict)]
        if [step.get("title") for step in steps] != [step.get("title") for step in self._steps]:
            self._wanted = None  # another plan
        self._steps = steps
        going = not idle and any(step.get("status") not in _OVER for step in steps)
        self.display = bool(steps) and (going if self._wanted is None else self._wanted)
        state = [(step.get("title"), step.get("status")) for step in steps]
        if self.display and state != self._drawn:
            self._drawn = state
            self.update(plan_rows(steps))

    def toggle(self) -> bool:
        """Show or hide the plan. False without one."""
        if not self._steps:
            return False
        self._wanted = not self.display
        self.display = self._wanted
        self._drawn = None
        if self.display:
            self.update(plan_rows(self._steps))
        return True


def plan_rows(steps: Sequence[dict[str, Any]]) -> Content:
    """One row a step. A long plan shows the rows around the step at work."""
    at = next((n for n, step in enumerate(steps) if step.get("status") not in _OVER), len(steps) - 1)
    first = max(0, min(at - 2, len(steps) - _SHOWN))
    rows = []
    for step in steps[first:first + _SHOWN]:
        mark, color, style = _MARKS.get(str(step.get("status")), ("□", TEXT, TEXT))
        rows.append(Content.assemble((f"{mark} ", color), (" ".join(str(step.get("title") or "").split()), style)))
    if len(steps) > _SHOWN:
        rows.append(Content.styled("  " + t("tui.plan.more", count=len(steps) - _SHOWN), GRAY))
    return Content("\n").join(rows)


__all__ = ["PlanPane", "plan_rows"]
