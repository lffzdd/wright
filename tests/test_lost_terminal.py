"""An interactive Wright does not outlive its terminal."""

import os
import signal
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Windows ends the programs of a closed console")

_PROGRAM = """
import os, signal, sys, time
signal.signal(signal.SIGHUP, signal.SIG_IGN)
from wright.interfaces import lost_terminal
lost_terminal._CHECK_SECONDS = 0.05
assert lost_terminal.end_with_terminal() is not None
time.sleep(0.3)
print("still here", flush=True)
time.sleep(60)
"""


def test_it_ends_with_the_terminal_although_the_signal_is_ignored():
    import pty

    pid, terminal = pty.fork()
    if pid == 0:
        os.execv(sys.executable, [sys.executable, "-c", _PROGRAM])
    try:
        seen = b""
        while b"still here" not in seen:  # an open terminal does not count as gone
            seen += os.read(terminal, 4096)
        os.close(terminal)
        until = time.monotonic() + 20
        while (ended := os.waitpid(pid, os.WNOHANG)) == (0, 0):
            assert time.monotonic() < until, "it goes on without a terminal"
            time.sleep(0.05)
        assert os.waitstatus_to_exitcode(ended[1]) == 129
        pid = 0
    finally:
        if pid:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)


def test_without_a_terminal_there_is_nothing_to_watch(monkeypatch):
    from wright.interfaces.lost_terminal import end_with_terminal

    with open(os.devnull, encoding="utf-8") as nothing:
        monkeypatch.setattr(sys, "stdin", nothing)
        assert end_with_terminal() is None
    monkeypatch.setattr(sys, "stdin", None)
    assert end_with_terminal() is None
