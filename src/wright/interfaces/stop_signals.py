"""Ending a process in order when a signal asks for it."""

from __future__ import annotations

import signal
import threading

_NAMES = ("SIGINT", "SIGTERM", "SIGHUP")


class StopSignals:
    """Remembers that a signal asked this process to end; made on the main thread.

    The handler only sets a flag. It runs between two steps of the main thread,
    which may be inside ``Event.wait`` and hold the lock that ``Event.set`` needs:
    setting the event there could wait for itself forever.
    """

    def __init__(self, *, second_kills: bool = False) -> None:
        self.received = False
        self._second_kills = second_kills
        self._numbers = [getattr(signal, name) for name in _NAMES if hasattr(signal, name)]
        for number in self._numbers:
            signal.signal(number, self._handle)

    def _handle(self, *_: object) -> None:
        if self._second_kills:
            for number in self._numbers:
                signal.signal(number, signal.SIG_DFL)
        self.received = True

    def wait(self, stop: threading.Event) -> None:
        """Return once a signal came or ``stop`` is set."""
        while not self.received and not stop.wait(0.5):  # a bounded wait lets Windows deliver signals
            pass


__all__ = ["StopSignals"]
