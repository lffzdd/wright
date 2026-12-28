"""End with the terminal, also when the signal for it does not come.

A closed window sends SIGHUP, which ends the process. Started by ``nohup`` or by a program
that ignores the signal, the process stays: the keyboard then reads as empty without end,
and nothing it writes arrives.
"""

from __future__ import annotations

import os
import select
import sys
import threading
import time
from collections.abc import Callable

_CHECK_SECONDS = 2.0


def terminal_gone(fd: int) -> bool:
    poll = select.poll()
    poll.register(fd, select.POLLOUT)  # macOS reports a hang-up only beside an event that was asked for
    return any(happened & (select.POLLHUP | select.POLLNVAL) for _fd, happened in poll.poll(0))


def terminal_descriptor() -> int | None:
    """The terminal this process reads from. None where there is none, or on Windows."""
    if not hasattr(select, "poll") or sys.stdin is None:
        return None
    try:
        fd = sys.stdin.fileno()
    except (OSError, ValueError):
        return None
    return fd if os.isatty(fd) else None


def _end() -> None:
    # As abrupt as the signal, and as safe: sessions are saved as they go, and commands end with their owner.
    # The main thread cannot be asked to do it. It may wait for output to be written.
    os._exit(129)


def end_with_terminal(end: Callable[[], None] = _end) -> threading.Thread | None:
    """Watch the terminal this process reads from. Nothing to do where there is none, or on Windows."""
    fd = terminal_descriptor()
    if fd is None:
        return None

    def watch() -> None:
        while not terminal_gone(fd):
            time.sleep(_CHECK_SECONDS)
        end()

    thread = threading.Thread(target=watch, name="terminal-watch", daemon=True)
    thread.start()
    return thread


__all__ = ["end_with_terminal", "terminal_descriptor", "terminal_gone"]
