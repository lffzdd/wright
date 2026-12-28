"""The small process a terminal waits for, so that Wright itself can leave the terminal.

A shell gives the prompt back when the process it started ends. Wright therefore runs as the
child of one that only waits: when the person leaves work running, the waiting one ends and
Wright goes on. Both are in the terminal's foreground group, so keys such as Ctrl+C and Ctrl+Z
reach Wright as they always did.

Free of the rest of Wright: this process stays for as long as the terminal is used.
"""

from __future__ import annotations

import os
import select
import signal
import socket
import sys

_LINE = "WRIGHT_LAUNCHER_FD"
_LEFT = b"left"


def can_launch() -> bool:
    """Whether a person started this in a terminal, and it is not the child already."""
    if sys.platform == "win32" or _LINE in os.environ or not sys.stdin or not sys.stdout:
        return False
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except ValueError:
        return False


def launch_and_wait() -> int:
    """Run this same command line again as a child, and return its exit code or 0 once it left."""
    ours, theirs = socket.socketpair()
    os.set_inheritable(theirs.fileno(), True)
    waker, woken = os.pipe()
    os.set_blocking(woken, False)
    signal.set_wakeup_fd(woken, warn_on_full_buffer=False)
    child = 0

    def forward(number: int, _frame: object) -> None:
        if child:
            os.kill(child, number)

    # Keys send these to Wright too, which decides; without handlers of its own this process would end.
    for number in (signal.SIGINT, signal.SIGQUIT, signal.SIGCHLD):
        signal.signal(number, lambda *_: None)
    signal.signal(signal.SIGTERM, forward)
    child = os.posix_spawn(sys.executable, [sys.executable, *sys.orig_argv[1:]], {**os.environ, _LINE: str(theirs.fileno())})
    theirs.close()
    while True:
        ready, _, _ = select.select([ours, waker], [], [])
        if waker in ready:
            os.read(waker, 512)
        if ours in ready:
            if ours.recv(16) == _LEFT:
                return 0
            return _exit_code(os.waitpid(child, 0)[1])
        ended, status = os.waitpid(child, os.WNOHANG | os.WUNTRACED)
        if ended and os.WIFSTOPPED(status):
            os.kill(os.getpid(), signal.SIGSTOP)  # the shell takes a job for stopped once all of it is
        elif ended:
            return _exit_code(status)


def _exit_code(status: int) -> int:
    code = os.waitstatus_to_exitcode(status)
    return 128 - code if code < 0 else code


class Launcher:
    """The child's line to the process that waits for it."""

    def __init__(self, line: socket.socket) -> None:
        self._line = line

    @classmethod
    def take(cls) -> Launcher | None:
        """Called once at the start, so that no command of the agent inherits the line."""
        number = os.environ.pop(_LINE, "")
        if not number.isdigit():
            return None
        try:
            line = socket.socket(fileno=int(number))
        except OSError:
            return None
        line.set_inheritable(False)
        return cls(line)

    def wait_until_gone(self) -> None:
        """Return when the waiting process ended, as when somebody killed it."""
        try:
            self._line.recv(1)
        except OSError:
            pass

    def leave(self) -> None:
        """Let the waiting process end, and with it the command in the shell."""
        try:
            self._line.sendall(_LEFT)
        except OSError:  # it went with the terminal
            pass


__all__ = ["Launcher", "can_launch", "launch_and_wait"]
