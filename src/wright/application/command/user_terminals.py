"""Interactive shells the person opens from the Web console.

Each terminal belongs to a project and outlives the page that opened it, so a
reload reattaches and replays recent output. These shells are the person's
own: the agent has no tool that reaches them.

Shells with integration mark where each command starts and ends (OSC 133, see
``infrastructure/runtime/shell_integration``); those marks say whether a
command is running. A shell without them never reports one.
"""

from __future__ import annotations

import codecs
import itertools
import os
import queue
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ...domain.gateway.terminal import (
    ITerminalLauncher,
    ITerminalProcess,
    TerminalUnavailable,
)

MAX_TERMINALS = 8
BACKLOG_CHARS = 200_000
_READ_TIMEOUT = 0.25
_COLS = (2, 500)
_ROWS = (1, 300)
_TITLE_LIMIT = 40
# OSC 133: C before a command runs; A (prompt start) or D (command done) once it has finished.
_MARK = re.compile("\x1b]133;([ACD])")
# A mark split across two reads is found by scanning the end of the previous one too.
_MARK_OVERLAP = len("\x1b]133;C")

TerminalEvent = tuple[str, Any]


class TerminalError(ValueError):
    pass


def _clamp(value: int, bounds: tuple[int, int]) -> int:
    return max(bounds[0], min(bounds[1], int(value)))


@dataclass
class _Terminal:
    terminal_id: str
    project_root: Path
    title: str
    process: ITerminalProcess
    created_at: float
    backlog: deque[str] = field(default_factory=deque)
    backlog_size: int = 0
    subscribers: set[queue.Queue[TerminalEvent]] = field(default_factory=set)
    exit_code: int | None = None
    ended: bool = False
    busy: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)

    def view(self) -> dict[str, Any]:
        return {
            "terminal_id": self.terminal_id,
            "title": self.title,
            "shell": os.path.basename(self.process.shell),
            "cwd": str(self.project_root),
            "created_at": self.created_at,
            "running": not self.ended,
            "busy": self.busy and not self.ended,
            "exit_code": self.exit_code,
        }


class UserTerminals:
    def __init__(self, launcher: ITerminalLauncher) -> None:
        self._launcher = launcher
        self._terminals: dict[str, _Terminal] = {}
        self._lock = threading.Lock()
        self._ids = itertools.count(1)

    def unavailable_reason(self) -> str | None:
        return self._launcher.unavailable_reason()

    def any_open(self) -> bool:
        with self._lock:
            return bool(self._terminals)

    def list(self, project_root: Path) -> list[dict[str, Any]]:
        root = project_root.resolve()
        with self._lock:
            rows = [item for item in self._terminals.values() if item.project_root == root]
        return [item.view() for item in sorted(rows, key=lambda item: item.created_at)]

    def open(self, project_root: Path, *, cols: int = 80, rows: int = 24, title: str = "") -> dict[str, Any]:
        root = project_root.resolve()
        with self._lock:
            if len(self._terminals) >= MAX_TERMINALS:
                raise TerminalError(f"at most {MAX_TERMINALS} terminals can be open")
            number = next(self._ids)
        try:
            process = self._launcher.spawn(root, _clamp(cols, _COLS), _clamp(rows, _ROWS))
        except TerminalUnavailable as exc:
            raise TerminalError(str(exc)) from exc
        terminal = _Terminal(
            terminal_id=f"term-{number}",
            project_root=root,
            title=self._title(title) or f"{os.path.basename(process.shell)} {number}",
            process=process,
            created_at=time.time(),
        )
        with self._lock:
            self._terminals[terminal.terminal_id] = terminal
        threading.Thread(target=self._pump, args=(terminal,), name=f"wright-{terminal.terminal_id}", daemon=True).start()
        return terminal.view()

    def rename(self, terminal_id: str, title: str) -> dict[str, Any]:
        terminal = self._get(terminal_id)
        cleaned = self._title(title)
        if not cleaned:
            raise TerminalError("title must not be empty")
        terminal.title = cleaned
        return terminal.view()

    def write(self, terminal_id: str, data: str) -> None:
        terminal = self._get(terminal_id)
        if not terminal.ended:
            terminal.process.write(data.encode("utf-8"))

    def resize(self, terminal_id: str, cols: int, rows: int) -> None:
        terminal = self._get(terminal_id)
        if not terminal.ended:
            terminal.process.resize(_clamp(cols, _COLS), _clamp(rows, _ROWS))

    def attach(self, terminal_id: str) -> tuple[str, queue.Queue[TerminalEvent]]:
        """Recent output, and a queue of what follows; ``busy`` changes and the exit arrive as events.

        The state at attach time is in ``list``."""
        terminal = self._get(terminal_id)
        inbox: queue.Queue[TerminalEvent] = queue.Queue()
        with terminal.lock:
            backlog = "".join(terminal.backlog)
            if terminal.ended:
                inbox.put(("exit", terminal.exit_code))
            else:
                terminal.subscribers.add(inbox)
        return backlog, inbox

    def detach(self, terminal_id: str, inbox: queue.Queue[TerminalEvent]) -> None:
        with self._lock:
            terminal = self._terminals.get(terminal_id)
        if terminal is not None:
            with terminal.lock:
                terminal.subscribers.discard(inbox)

    def close(self, terminal_id: str) -> None:
        with self._lock:
            terminal = self._terminals.pop(terminal_id, None)
        if terminal is None:
            raise TerminalError("terminal was not found")
        terminal.process.close()

    def shutdown(self) -> None:
        with self._lock:
            terminals = list(self._terminals.values())
            self._terminals.clear()
        for terminal in terminals:
            terminal.process.close()

    def _get(self, terminal_id: str) -> _Terminal:
        with self._lock:
            terminal = self._terminals.get(terminal_id)
        if terminal is None:
            raise TerminalError("terminal was not found")
        return terminal

    @staticmethod
    def _title(title: str) -> str:
        return " ".join(title.split())[:_TITLE_LIMIT]

    def _pump(self, terminal: _Terminal) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        previous = ""
        while True:
            data = terminal.process.read(_READ_TIMEOUT)
            if data is None:
                break
            if data:
                text = decoder.decode(data)
                self._publish(terminal, text)
                self._track_busy(terminal, previous[-_MARK_OVERLAP:] + text)
                previous = text
        tail = decoder.decode(b"", final=True)
        if tail:
            self._publish(terminal, tail)
        code = terminal.process.exit_code()
        deadline = time.monotonic() + 2
        while code is None and time.monotonic() < deadline:
            time.sleep(0.05)
            code = terminal.process.exit_code()
        with terminal.lock:
            terminal.ended = True
            terminal.busy = False
            terminal.exit_code = code
            subscribers = list(terminal.subscribers)
            terminal.subscribers.clear()
        for inbox in subscribers:
            inbox.put(("exit", code))

    @staticmethod
    def _track_busy(terminal: _Terminal, text: str) -> None:
        marks = _MARK.findall(text)
        if not marks:
            return
        busy = marks[-1] == "C"
        with terminal.lock:
            if busy == terminal.busy:
                return
            terminal.busy = busy
            subscribers = list(terminal.subscribers)
        for inbox in subscribers:
            inbox.put(("busy", busy))

    @staticmethod
    def _publish(terminal: _Terminal, text: str) -> None:
        with terminal.lock:
            terminal.backlog.append(text)
            terminal.backlog_size += len(text)
            while terminal.backlog_size > BACKLOG_CHARS and len(terminal.backlog) > 1:
                terminal.backlog_size -= len(terminal.backlog.popleft())
            subscribers = list(terminal.subscribers)
        for inbox in subscribers:
            inbox.put(("output", text))


__all__ = ["BACKLOG_CHARS", "MAX_TERMINALS", "TerminalError", "UserTerminals"]
