"""Brings a session's goal back to the queue, at once or later."""

from __future__ import annotations

import queue
import threading
import time

# Timers stand still while the computer sleeps, so the time is looked at this often.
_LOOK_SECONDS = 30.0


class GoalClock:
    """At most one ``GOAL_DUE`` counts: the latest one asked for. Never runs the agent itself."""

    def __init__(self, event_queue: queue.Queue[tuple[str, object]]) -> None:
        self._events = event_queue
        self._lock = threading.Lock()
        self._current = 0
        self._timer: threading.Timer | None = None
        self._closed = False
        # The check whether the goal is reached is running now.
        self.judging = False

    def ask(self, at: float | None = None) -> None:
        """Bring the goal back at ``at``, or now."""
        with self._lock:
            self._drop_timer()
            if self._closed:
                return
            self._current += 1
            self._wait(self._current, at)

    def cancel(self) -> None:
        """Whatever was asked for no longer counts."""
        with self._lock:
            self._drop_timer()
            self._current += 1

    def is_current(self, ticket: object) -> bool:
        with self._lock:
            return not self._closed and ticket == self._current

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._drop_timer()

    def _wait(self, ticket: int, at: float | None) -> None:
        left = 0.0 if at is None else at - time.time()
        if left <= 0:
            self._events.put(("GOAL_DUE", ticket))
            return
        self._timer = threading.Timer(min(left, _LOOK_SECONDS), self._look, (ticket, at))
        self._timer.daemon = True
        self._timer.start()

    def _look(self, ticket: int, at: float) -> None:
        with self._lock:
            if not self._closed and ticket == self._current:
                self._wait(ticket, at)

    def _drop_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None


__all__ = ["GoalClock"]
