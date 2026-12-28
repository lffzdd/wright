"""A real ``wright --ui cli|tui`` process on a pseudo-terminal, with the screen a person would see."""

from __future__ import annotations

import contextlib
import fcntl
import os
import pty
import re
import select
import signal
import struct
import subprocess
import sys
import termios
import threading
import time
from pathlib import Path

TIMEOUT = 45.0
COLUMNS, ROWS = 110, 40

_CONTROL = re.compile(
    r"\x1b\[(?P<args>[0-9;?<>=]*)(?P<extra>[ $]*)(?P<final>[@-~])"
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|\x1b[P_^X][^\x1b]*\x1b\\"
    r"|\x1b[()][0-9A-Za-z]|\x1b[=>78DEHMc]"
)


class Screen:
    """The few control sequences prompt_toolkit, Rich and Textual use to draw."""

    def __init__(self) -> None:
        self.cells = [[" "] * COLUMNS for _ in range(ROWS)]
        self.scrolled: list[str] = []
        self.row = self.column = 0

    def text(self) -> str:
        return "\n".join("".join(row).rstrip() for row in self.cells)

    def feed(self, data: str) -> str:
        """Draw, and return what is an unfinished sequence at the end."""
        position = 0
        while position < len(data):
            character = data[position]
            if character == "\x1b":
                match = _CONTROL.match(data, position)
                if match is None:
                    if len(data) - position < 64:
                        return data[position:]
                    position += 1
                    continue
                if match["final"]:
                    self._control(match["args"], match["final"])
                position = match.end()
                continue
            self._put(character)
            position += 1
        return ""

    def _put(self, character: str) -> None:
        if character == "\r":
            self.column = 0
        elif character == "\n":
            self._line_down()
        elif character == "\b":
            self.column = max(0, self.column - 1)
        elif character >= " ":
            if self.column >= COLUMNS:
                self.column = 0
                self._line_down()
            self.cells[self.row][self.column] = character
            self.column += 1

    def _line_down(self) -> None:
        if self.row < ROWS - 1:
            self.row += 1
            return
        self.scrolled.append("".join(self.cells.pop(0)).rstrip())
        self.cells.append([" "] * COLUMNS)

    def _control(self, args: str, final: str) -> None:
        if args[:1] in {"?", "<", ">", "="}:
            return
        numbers = [int(part) if part.isdigit() else 0 for part in args.split(";")]
        first = numbers[0]
        if final in "Hf":
            self.row = min(max(first, 1), ROWS) - 1
            self.column = min(max(numbers[1] if len(numbers) > 1 else 1, 1), COLUMNS) - 1
        elif final == "A":
            self.row = max(0, self.row - (first or 1))
        elif final == "B":
            self.row = min(ROWS - 1, self.row + (first or 1))
        elif final == "C":
            self.column = min(COLUMNS - 1, self.column + (first or 1))
        elif final == "D":
            self.column = max(0, self.column - (first or 1))
        elif final == "G":
            self.column = min(max(first, 1), COLUMNS) - 1
        elif final == "K":
            start, end = [(self.column, COLUMNS), (0, self.column + 1), (0, COLUMNS)][min(first, 2)]
            self.cells[self.row][start:end] = [" "] * (min(end, COLUMNS) - start)
        elif final == "J":
            rows = range(ROWS) if first >= 2 else range(self.row + 1, ROWS) if first == 0 else range(self.row)
            for row in rows:
                self.cells[row] = [" "] * COLUMNS
            if first == 0:
                self._control("", "K")


# As in a real terminal, where Ctrl+C is a signal whenever no program reads the keys itself.
_IN_TERMINAL = (
    "import fcntl, os, sys, termios\n"
    "fcntl.ioctl(0, termios.TIOCSCTTY, 0)\n"
    "os.execv(sys.executable, [sys.executable, *sys.argv[1:]])\n"
)


class Terminal:
    def __init__(self, ui: str, workspace: Path, env: dict[str, str], *arguments: str) -> None:
        self.ui = ui
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLUMNS, 0, 0))
        self.process = subprocess.Popen(
            [sys.executable, "-c", _IN_TERMINAL, "-m", "wright.main", "--ui", ui, *arguments],
            stdin=slave, stdout=slave, stderr=slave, cwd=workspace, start_new_session=True,
            env={**env, "TERM": "xterm-256color", "COLUMNS": str(COLUMNS), "LINES": str(ROWS)},
        )
        os.close(slave)
        self._master = master
        self._pid = 0
        self._screen = Screen()
        self._changed = threading.Condition()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        rest, undecoded = "", b""
        while True:
            try:
                # macOS does not close a terminal while something reads from it.
                while not select.select([self._master], [], [], 0.1)[0]:
                    pass
                data = os.read(self._master, 65536)
            except (OSError, ValueError):
                data = b""
            if not data:
                return
            undecoded += data
            try:
                text, undecoded = undecoded.decode(), b""
            except UnicodeDecodeError as exc:
                text, undecoded = undecoded[:exc.start].decode(), undecoded[exc.start:]
            with self._changed:
                rest = self._screen.feed(rest + text)
                position = f"\x1b[{self._screen.row + 1};{self._screen.column + 1}R".encode()
                self._changed.notify_all()
            if "\x1b[6n" in text and self._master >= 0:  # prompt_toolkit asks where the cursor is
                with contextlib.suppress(OSError):  # the window closes just now
                    self.type(position.decode())

    @property
    def screen(self) -> str:
        with self._changed:
            return self._screen.text()

    @property
    def output(self) -> str:
        """The screen and what has scrolled off above it."""
        with self._changed:
            return "\n".join([*self._screen.scrolled, self._screen.text()])

    def type(self, text: str) -> None:
        os.write(self._master, text.encode())

    def send(self, text: str) -> None:
        self.type(text)
        time.sleep(0.3)  # a return in the same read as the text counts as pasted
        self.type("\r")

    def _until(self, condition, what: str) -> None:
        deadline = time.monotonic() + TIMEOUT
        with self._changed:
            while not condition():
                if not self._changed.wait(min(0.5, max(0.0, deadline - time.monotonic()))) and (
                    time.monotonic() >= deadline
                ):
                    raise AssertionError(
                        f"{what}; exit code {self.process.poll()}, the {self.ui} shows:\n"
                        + "\n".join([*self._screen.scrolled[-40:], self._screen.text()])
                    )

    def wait_for(self, text: str, *, after: str = "") -> None:
        """Text may be broken over lines or drawn inside a frame, so blanks and borders do not count."""
        wanted, start = _squeeze(text), _squeeze(after)
        self._until(
            lambda: wanted in _squeeze("\n".join([*self._screen.scrolled, self._screen.text()])).partition(start)[2]
            if start else wanted in _squeeze("\n".join([*self._screen.scrolled, self._screen.text()])),
            f"{text!r} never appeared",
        )

    def wait_until_gone(self, text: str) -> None:
        self._until(lambda: _squeeze(text) not in _squeeze(self._screen.text()), f"{text!r} stayed on the screen")

    def shows(self, text: str) -> bool:
        return _squeeze(text) in _squeeze(self.output)

    @property
    def pid(self) -> int:
        """Of Wright itself. The process the shell started only waits for it."""
        if self._pid == 0:
            deadline = time.monotonic() + TIMEOUT
            while not (found := subprocess.run(["pgrep", "-P", str(self.process.pid)], capture_output=True, text=True).stdout.split()):
                assert time.monotonic() < deadline and self.process.poll() is None, self.output
                time.sleep(0.05)
            self._pid = int(found[0])
        return self._pid

    def signal(self, number: int) -> None:
        os.kill(self.pid, number)

    def kill(self) -> None:
        self.signal(signal.SIGKILL)
        self.process.wait(10)

    def close_window(self) -> None:
        """As a terminal program does: the screen goes, and with it the signal to the shell's job."""
        assert self.pid
        master, self._master = self._master, -1
        os.close(master)
        self.process.wait(10)

    def stop(self) -> None:
        if self.process.poll() is None:
            self.kill()
        self._reader.join(2)
        if self._master >= 0:
            os.close(self._master)


def _squeeze(text: str) -> str:
    return re.sub(r"[\s│┃▌▐▎▕▏█▁▔|]+", "", text)
