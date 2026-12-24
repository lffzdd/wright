"""The line above the message box: what Wright is doing now and for how long."""

from __future__ import annotations

import time

from textual.widgets import Static

from ..i18n import t
from .format import duration_text, tool_call_line
from .renderer import TUIRenderer

_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
_FRAME_SECONDS = 0.1


def activity_text(renderer: TUIRenderer, execution: str, now: float) -> str:
    """Empty when nothing goes on. A queued message has its reason in the transcript."""
    if execution == "cancelling":
        doing = t("tui.activity.stopping")
    elif execution == "waiting_for_input":
        doing = t("tui.activity.waiting")
    elif execution == "queued":
        doing = t("tui.activity.queued")
    elif execution == "running":
        tools = renderer.running_tools()
        if tools:
            doing = tool_call_line(tools[-1])
            if len(tools) > 1:
                doing += "  " + t("tui.activity.more", count=len(tools) - 1)
        else:
            doing = t("tui.activity.writing" if renderer.content else "tui.activity.thinking")
    else:
        return ""
    started = renderer.turn_started
    return f"{doing}  ·  {duration_text(now - started)}" if started is not None else doing


class Activity(Static):
    """Always one line high, so that the transcript does not jump when a turn starts or ends."""

    def __init__(self) -> None:
        super().__init__("", id="activity", markup=False)
        self._renderer: TUIRenderer | None = None
        self._execution = "idle"
        self._shown = ""

    def on_mount(self) -> None:
        self.set_interval(_FRAME_SECONDS, self._draw)

    def follow(self, renderer: TUIRenderer, execution: str) -> None:
        self._renderer, self._execution = renderer, execution
        self._draw()

    def _draw(self) -> None:
        now = time.monotonic()
        text = activity_text(self._renderer, self._execution, now) if self._renderer is not None else ""
        if text:
            text = f"{_FRAMES[int(now / _FRAME_SECONDS) % len(_FRAMES)]} {text}"
        if text != self._shown:
            self._shown = text
            self.update(text)


__all__ = ["Activity", "activity_text"]
