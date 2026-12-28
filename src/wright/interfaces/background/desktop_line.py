"""What the desktop app tells the console it started, over the console's standard input.

The end of input means that the app is gone, also when it was killed or crashed: the console then
ends in order. The line ``leave`` comes first when the person quits and wants the work to go on.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable

_LEAVE = b"leave"


def _own_line() -> int:
    """Takes the line off standard input: a program started here would read from it, and on Windows, where
    one waits to read, every other that only asks what its input is waits as well."""
    line = os.dup(0)
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)
    os.close(nothing)
    return line


class DesktopLine:
    def __init__(self, *, end: Callable[[], None], leave: Callable[[], None], descriptor: int = 0) -> None:
        self._end = end
        self._leave = leave
        self._descriptor = descriptor

    def start(self) -> None:
        if self._descriptor == 0:
            self._descriptor = _own_line()
        threading.Thread(target=self._follow, name="desktop-line", daemon=True).start()

    def _follow(self) -> None:
        said = b""
        while True:
            try:
                more = os.read(self._descriptor, 256)
            except OSError:
                more = b""
            if not more:
                self._end()
                return
            said += more
            *lines, said = said.split(b"\n")
            if any(line.strip() == _LEAVE for line in lines):
                self._leave()
                return


__all__ = ["DesktopLine"]
