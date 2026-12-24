"""A pipe or terminal is closed only once nobody reads or writes it.

The system gives the number of a closed descriptor to the next file that is
opened. A thread still about to use the old number then takes part of what
belongs to the new one.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from contextlib import suppress

import pytest

from wright.infrastructure.runtime import local
from wright.infrastructure.runtime.local import LocalExecutionBackend


class _LateReader:
    """A pipe whose reads after the first begin late, as when their thread is not scheduled at once."""

    def __init__(self, stream, late: threading.Event) -> None:
        self._stream, self._late, self._reads = stream, late, 0

    def read(self, size):
        number = self._stream.fileno()
        self._reads += 1
        if self._reads > 1:
            self._late.wait(5)
        return os.read(number, size)

    def close(self):
        self._stream.close()


def test_a_search_that_stopped_early_does_not_take_from_the_next(tmp_path, monkeypatch):
    late, spawn = threading.Event(), local._spawn_search

    def spawn_late(argv):
        process = spawn(argv)
        process.stdout = _LateReader(process.stdout, late)
        return process

    backend = LocalExecutionBackend(tmp_path, lambda: tmp_path)
    monkeypatch.setattr(local, "_spawn_search", spawn_late)
    before = set(threading.enumerate())
    first = backend.search_text(b"".join(b"error %d\n" % number for number in range(9_000)), "error")
    next(first)
    waiting = set(threading.enumerate()) - before
    first.close()

    def spawn_after_the_late_read(argv):
        process = spawn(argv)
        with suppress(subprocess.TimeoutExpired):  # it cannot end while the pipe is full
            process.wait(1)
        late.set()
        for thread in waiting:
            thread.join(5)
        return process

    monkeypatch.setattr(local, "_spawn_search", spawn_after_the_late_read)
    found = [match.text for match in backend.search_text(b"".join(b"error %d\n" % number for number in range(1_000)), "error")]
    assert len(found) == 1_000


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX terminals")
@pytest.mark.parametrize("use", [lambda terminal: terminal.write(b"typed"), lambda terminal: terminal.read(0.1)])
def test_a_closed_terminal_does_not_touch_the_next_file(tmp_path, monkeypatch, use):
    from wright.infrastructure.runtime import pty_terminal

    leader, follower = os.openpty()
    process = subprocess.Popen(["true"], start_new_session=True)
    process.wait()
    terminal = pty_terminal.PtyTerminal(process, leader, "sh")
    os.write(follower, b"waiting output\n")
    other = tmp_path / "other"
    other.write_bytes(b"other content")
    opened = []

    def meanwhile(name):
        """Close the terminal and open another file right before the system call."""
        real = getattr(os, name)

        def call(number, *args):
            monkeypatch.setattr(pty_terminal.os, name, real)
            closing = threading.Thread(target=terminal.close, daemon=True)
            closing.start()
            closing.join(0.3)  # still waiting is right: the terminal is in use
            opened.append(os.open(other, os.O_RDWR))
            return real(number, *args)

        monkeypatch.setattr(pty_terminal.os, name, call)

    meanwhile("write")
    meanwhile("read")
    result = use(terminal)
    monkeypatch.undo()
    try:
        assert opened and other.read_bytes() == b"other content" and b"other" not in (result or b"")
    finally:
        for number in (follower, *opened):
            os.close(number)
