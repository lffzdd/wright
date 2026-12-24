"""The line above the message box: what Wright is doing now and for how long."""

from __future__ import annotations

import time

from textual.widgets import Static

from ..i18n import t
from ..rendering.activity import FRAME_SECONDS, activity_line, spinner
from .format import tool_call_line
from .renderer import TUIRenderer


def activity_text(renderer: TUIRenderer, execution: str, now: float) -> str:
    """Empty when nothing goes on. A queued message has its reason in the transcript."""
    if execution == "cancelling":
        doing = t("activity.stopping")
    elif execution == "waiting_for_input":
        doing = t("activity.waiting")
    elif execution == "queued":
        doing = t("activity.queued")
    elif execution == "running":
        tools = renderer.running_tools()
        if tools:
            doing = tool_call_line(tools[-1])
            if len(tools) > 1:
                doing += "  " + t("activity.more", count=len(tools) - 1)
        else:
            doing = t("activity.writing" if renderer.content else "activity.thinking")
    else:
        return ""
    return activity_line(doing, renderer.turn_started, now)


class Activity(Static):
    """Always one line high, so that the transcript does not jump when a turn starts or ends."""

    def __init__(self) -> None:
        super().__init__("", id="activity", markup=False)
        self._renderer: TUIRenderer | None = None
        self._execution = "idle"
        self._shown = ""

    def on_mount(self) -> None:
        self.set_interval(FRAME_SECONDS, self._draw)

    def follow(self, renderer: TUIRenderer, execution: str) -> None:
        self._renderer, self._execution = renderer, execution
        self._draw()

    def _draw(self) -> None:
        now = time.monotonic()
        text = activity_text(self._renderer, self._execution, now) if self._renderer is not None else ""
        if text:
            text = f"{spinner(now)} {text}"
        if text != self._shown:
            self._shown = text
            self.update(text)


__all__ = ["Activity", "activity_text"]
