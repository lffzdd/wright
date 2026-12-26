"""The line above the message box: what Wright is doing now and for how long."""

from __future__ import annotations

import time

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Static

from ..i18n import t
from ..rendering.activity import FRAME_SECONDS, duration_text, spinner
from .format import tool_call_line
from .renderer import TUIRenderer


def activity_text(renderer: TUIRenderer, execution: str) -> str:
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
    return doing


class Activity(Horizontal):
    """What goes on and for how long; at the right the time of the whole turn and a way to stop it.

    Always as high, so that the transcript does not jump when a turn starts or ends.
    """

    def __init__(self) -> None:
        super().__init__(id="activity")
        self._renderer: TUIRenderer | None = None
        self._execution = "idle"
        self._doing, self._since = "", 0.0
        self._shown: tuple[str, str] = ("", "")

    def compose(self) -> ComposeResult:
        yield Static("", id="doing", markup=False)
        yield Static("", id="turn-time", markup=False)
        yield StopButton(f"[{t('tui.stop')}]", id="stop", markup=False)

    def refresh_language(self) -> None:
        self.query_one("#stop", Static).update(f"[{t('tui.stop')}]")

    def on_mount(self) -> None:
        self.set_interval(FRAME_SECONDS, self._draw)

    def follow(self, renderer: TUIRenderer, execution: str) -> None:
        self._renderer, self._execution = renderer, execution
        self._draw()

    def _draw(self) -> None:
        if self._renderer is None or not self.is_mounted:
            return
        now = time.monotonic()
        doing = activity_text(self._renderer, self._execution)
        if doing != self._doing:
            self._doing, self._since = doing, now
        started = self._renderer.turn_started
        turn = duration_text(now - started) if doing and started is not None else ""
        phase = duration_text(now - self._since)
        line = f"{spinner(now)} {doing}{f'  {phase}' if phase != turn else ''}" if doing else ""
        if (line, turn) == self._shown:
            return
        self._shown = (line, turn)
        self.query_one("#doing", Static).update(line)
        self.query_one("#turn-time", Static).update(turn)
        stop = self.query_one("#stop")
        stop.display = bool(doing) and self._execution not in {"cancelling", "waiting_for_input"}


class StopButton(Static):
    def on_click(self) -> None:
        self.app.action_stop_turn()


__all__ = ["Activity", "activity_text"]
