"""The terminal an interface runs in, and going on without it."""

from __future__ import annotations

import os
import signal
import sys
import threading
import time
from collections.abc import Callable

from ..lost_terminal import terminal_descriptor, terminal_gone
from .launcher import Launcher

_CHECK_SECONDS = 2.0
# How long the interface may take to stop drawing once its terminal is gone.
_UNWIND_SECONDS = 20.0


class TerminalHome:
    """Notices the end of the terminal, and lets the process leave it."""

    def __init__(self, launcher: Launcher | None) -> None:
        self._launcher = launcher
        # Called once when the terminal is gone. The process has left it by then, and ``unwound`` must follow.
        self.on_lost: Callable[[], None] | None = None
        self._fd = terminal_descriptor()
        self._hung_up = threading.Event()
        self._left = threading.Event()
        self._unwound = threading.Event()

    @property
    def can_leave(self) -> bool:
        """Whether the shell gets its prompt back when this process goes on without the terminal."""
        return self._launcher is not None and self._fd is not None

    @property
    def lost(self) -> bool:
        """The terminal is gone. Asks the system: the end of input arrives before anything else says so."""
        if self._hung_up.is_set():
            return True
        if self._fd is None or self._left.is_set() or not terminal_gone(self._fd):
            return False
        self._hung_up.set()
        return True

    def watch(self) -> None:
        """From now on this process ends with its terminal, or calls ``on_lost`` where an interface has set it."""
        if self._fd is None:
            return
        if threading.current_thread() is threading.main_thread() and hasattr(signal, "SIGHUP"):
            signal.signal(signal.SIGHUP, self._hang_up)
        threading.Thread(target=self._watch, name="terminal-watch", daemon=True).start()
        if self._launcher is not None:
            threading.Thread(target=self._follow_launcher, args=(self._launcher,), name="launcher-watch", daemon=True).start()

    def _hang_up(self, *_: object) -> None:
        self._hung_up.set()

    def _watch(self) -> None:
        while not self.lost:
            if self._left.is_set():
                return
            self._hung_up.wait(_CHECK_SECONDS)
        if self._left.is_set():
            return
        if self.on_lost is None:
            os._exit(129)
        self.leave()
        self.on_lost()
        if not self._unwound.wait(_UNWIND_SECONDS):
            os._exit(129)

    def _follow_launcher(self, launcher: Launcher) -> None:
        """Whoever kills the command they started means Wright, unless it ended with the terminal."""
        launcher.wait_until_gone()
        until = time.monotonic() + 1.0
        while time.monotonic() < until and not self._left.is_set():
            if self.lost:
                return
            time.sleep(0.05)
        if not self._left.is_set() and not self.lost:
            os._exit(137)

    def unwound(self) -> None:
        """The interface no longer uses the terminal; from here on the caller sees to the end of the process."""
        self._unwound.set()

    def leave(self) -> None:
        """Give the terminal back. Nothing here reads or writes it afterwards."""
        if self._left.is_set():
            return
        self._left.set()
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.flush()
            except (OSError, ValueError, AttributeError):
                pass
        nothing = os.open(os.devnull, os.O_RDWR)
        for number in (0, 1, 2):
            os.dup2(nothing, number)
        if nothing > 2:
            os.close(nothing)
        if self._launcher is not None:
            self._launcher.leave()
        try:
            os.setsid()
        except (OSError, AttributeError):  # the shell started this process itself, which then leads a group already
            pass


__all__ = ["TerminalHome"]
