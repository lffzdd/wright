import os
import re
import signal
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
        # The shell prompt may follow the terminal's echo of the next command.
        terminal.write(b"printf '\\nafter-%s\\n' interrupt\r")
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


def test_ctrl_c_works_when_wright_itself_ignores_interrupts(tmp_path, plain_shell):
    # A shell script's `wright &` starts it that way, and an ignored signal is inherited.
    before = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        terminal = PtyTerminalLauncher().spawn(tmp_path, 80, 24)
    finally:
        signal.signal(signal.SIGINT, before)
    try:
        terminal.write(b"echo ready-$((40+2))\r")
        _read_until(terminal, b"ready-42")
        terminal.write(b"sleep 30\r")
        time.sleep(0.5)
        terminal.write(b"\x03")
        terminal.write(b"printf '\\nafter-%s\\n' interrupt\r")
        _read_until(terminal, b"\nafter-interrupt")
    finally:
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


@pytest.mark.parametrize("shell", ["/bin/zsh", "/bin/bash"])
def test_shell_integration_marks_commands_and_keeps_the_users_startup_files(tmp_path, monkeypatch, shell):
    if not os.access(shell, os.X_OK):
        pytest.skip(f"{shell} is not installed")
    home = tmp_path / "home"
    home.mkdir()
    # The person's own files still run: each sets a variable the shell can print.
    (home / ".zshrc").write_text("export FROM_RC=zshrc\n")
    (home / ".bash_profile").write_text("export FROM_RC=bash_profile\n")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("SHELL", shell)
    monkeypatch.delenv("ZDOTDIR", raising=False)
    terminal = PtyTerminalLauncher().spawn(tmp_path, 80, 24)
    try:
        terminal.write(b"echo rc-$FROM_RC; echo zd-${ZDOTDIR:-unset}-end; echo done-$((40+2))\r")
        output = _read_until(terminal, b"done-42")
        text = _ESCAPES.sub(b"", output)
        assert b"rc-zshrc" in text or b"rc-bash_profile" in text
        if shell.endswith("zsh"):
            # zsh is handed back the person's own startup directory.
            assert f"zd-{home}-end".encode() in text
            assert b"\x1b]133;C\x07" in output
        # Every shell marks the prompt; bash before 4.4 cannot mark the command start.
        assert b"\x1b]133;D\x07" in output
    finally:
        terminal.close()
