"""Tell a person who looks elsewhere that a turn ended or waits for them.

The terminal does the notifying: it gets an escape sequence it shows as a
desktop notification, or a bell, which most terminals show on their tab or icon.
Both also work over SSH.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Mapping
from typing import Any

from ...application.session_runtime.events import UiEventEnvelope
from ..i18n import t
from .offers import worded

# Without word from the terminal on whether it is in view, only a turn that took
# this long is worth a notification: people rarely keep watching for longer.
LONG_TURN_SECONDS = 15.0
_MAX_TEXT = 120
_BELL = "\a"
# TERM_PROGRAM of terminals that show OSC 9 as a notification.
_OSC9_PROGRAMS = frozenset({"iTerm.app", "ghostty", "WezTerm", "WarpTerminal", "kitty"})
_OSC9_TERMS = ("xterm-kitty", "xterm-ghostty")


def notification_sequence(text: str, method: str, environment: Mapping[str, str] = os.environ) -> str:
    """What to write to the terminal. ``method`` is the ``ui.terminal_notifications`` setting."""
    if method == "off":
        return ""
    if method == "bell" or not _shows_osc9(environment):
        return _BELL
    # The text may come from a model or a file name: no control characters, which could end the sequence.
    line = " ".join("".join(char if char.isprintable() else " " for char in text).split())
    if len(line) > _MAX_TEXT:
        line = line[: _MAX_TEXT - 1] + "…"
    # Led by the name, it cannot be taken for one of OSC 9's numbered commands either.
    return f"\x1b]9;Wright: {line}\a"


def _shows_osc9(environment: Mapping[str, str]) -> bool:
    if environment.get("TMUX") or environment.get("TERM", "").startswith(("screen", "tmux")):
        return False  # a multiplexer keeps the sequence to itself, and passes the bell on
    return (
        environment.get("TERM_PROGRAM") in _OSC9_PROGRAMS
        or environment.get("LC_TERMINAL") == "iTerm2"
        or environment.get("TERM", "").startswith(_OSC9_TERMS)
    )


class TurnNotifier:
    """Follows a session's events and writes a notification when one is due.

    ``in_view`` says whether the terminal has the focus, or None when it does not tell.
    """

    def __init__(
        self,
        write: Callable[[str], None],
        method: str = "auto",
        *,
        in_view: Callable[[], bool | None] = lambda: None,
        environment: Mapping[str, str] = os.environ,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._write = write
        self._method = method
        self._in_view = in_view
        self._environment = environment
        self._clock = clock
        self._session_id = ""
        self._started: float | None = None
        self._answer = ""

    def __call__(self, event: UiEventEnvelope) -> None:
        payload = event.payload
        if event.session_id != self._session_id:  # another session is shown now
            self._session_id, self._started, self._answer = event.session_id, None, ""
        if event.type == "interaction.requested":
            if self._in_view() is not True:
                self._send(_request_text(payload))
            return
        if payload.get("agent_depth"):
            return
        if event.type == "turn.started":
            self._started, self._answer = self._clock(), ""
        elif event.type == "content.final":
            content = payload.get("content")
            self._answer = content if isinstance(content, str) else ""
        elif event.type in {"turn.completed", "turn.failed"}:
            started, self._started = self._started, None
            in_view = self._in_view()
            # A turn that ran before this window joined it is taken for a long one.
            long = started is None or self._clock() - started >= LONG_TURN_SECONDS
            if in_view is False or (in_view is None and long):
                failed = event.type == "turn.failed"
                self._send(t("notify.failed") if failed else self._answer.strip() or t("notify.done"))
        elif event.type == "turn.cancelled":
            self._started = None

    def _send(self, text: str) -> None:
        if sequence := notification_sequence(text, self._method, self._environment):
            self._write(sequence)


def _request_text(payload: dict[str, Any]) -> str:
    if payload.get("kind") == "permission":
        return t("notify.permission", tool=str(payload.get("tool_name") or ""))
    return t("notify.question", question=str(worded(payload).get("question") or ""))


__all__ = ["LONG_TURN_SECONDS", "TurnNotifier", "notification_sequence"]
