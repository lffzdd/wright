import re
import sys
import time

import pytest

from wright.infrastructure.runtime.pty_terminal import (
    PtyTerminalLauncher,
    terminal_environment,
)

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX pseudo-terminals only")

_ESCAPES = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")


def _read_until(terminal, needle: bytes, timeout: float = 10.0) -> bytes:
    seen = b""
    deadline = time.monotonic() + timeout
    while needle not in _ESCAPES.sub(b"", seen):
        assert time.monotonic() < deadline, f"{needle!r} not seen in {seen[-400:]!r}"
        chunk = terminal.read(0.2)
        assert chunk is not None, f"terminal closed before {needle!r}: {seen[-400:]!r}"
        seen += chunk
    return seen


@pytest.fixture
def plain_shell(monkeypatch):
    # The person's own shell may load slow startup files; sh keeps the test quick.
    monkeypatch.setenv("SHELL", "/bin/sh")
    monkeypatch.setenv("ENV", "")


def test_runs_commands_in_the_project_and_ctrl_c_stops_the_foreground_job(tmp_path, plain_shell):
    terminal = PtyTerminalLauncher().spawn(tmp_path, 80, 24)
    try:
        terminal.write(b"echo ready-$((40+2)); pwd; echo done-pwd\r")
        output = _read_until(terminal, b"\ndone-pwd")
        assert b"ready-42" in output
        assert str(tmp_path.resolve()).encode() in output

        terminal.write(b"sleep 30\r")
        time.sleep(0.5)
        interrupted = time.monotonic()
        terminal.write(b"\x03")
        terminal.write(b"echo after-interrupt\r")
        # The echo only runs once sleep has ended, so seeing it early means Ctrl+C stopped sleep.
        _read_until(terminal, b"\nafter-interrupt", timeout=10)
        assert time.monotonic() - interrupted < 10
        assert terminal.exit_code() is None
    finally:
        started = time.monotonic()
        terminal.close()
    assert time.monotonic() - started < 3
    assert terminal.exit_code() is not None
    terminal.close()


def test_exit_ends_the_output(tmp_path, plain_shell):
    terminal = PtyTerminalLauncher().spawn(tmp_path, 80, 24)
    terminal.write(b"exit 7\r")
    deadline = time.monotonic() + 10
    while terminal.read(0.2) is not None:
        assert time.monotonic() < deadline
    while terminal.exit_code() is None:
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert terminal.exit_code() == 7
    terminal.close()


def test_wright_secrets_stay_out_of_the_shell_environment(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("HOME", "/home/person")

    env = terminal_environment("/bin/zsh")

    assert "OPENAI_API_KEY" not in env
    assert env["HOME"] == "/home/person"
    assert env["SHELL"] == "/bin/zsh" and env["TERM"] == "xterm-256color"
