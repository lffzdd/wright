"""The user's login shell on a pseudo-terminal (macOS and Linux).

The shell runs as the current account, with no sandbox: it is the person's own
terminal. Wright's process environment is not passed through, so API keys
loaded from Wright's ``.env`` stay out of it; the login shell rebuilds the rest
from the person's own startup files.
"""

from __future__ import annotations

import os
import select
import signal
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

from ...domain.gateway.terminal import TerminalUnavailable
from .shell_integration import ShellIntegration

try:  # POSIX only; Windows has no termios.
    import fcntl
    import termios
except ImportError:  # pragma: no cover - exercised on Windows only
    fcntl = termios = None  # type: ignore[assignment]

_KEPT_ENV = ("HOME", "USER", "LOGNAME", "PATH", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "TZ")
_READ_CHUNK = 65536
_CLOSE_GRACE_SECONDS = 1.0
# Runs in the new session: takes the terminal as its controlling tty, so Ctrl+C
# and job control reach the shell's foreground job, then becomes the shell.
# Ignored signals are inherited, and a script's `wright &` ignores these two; the
# shell would pass that on, and Ctrl+C would stop nothing.
_ENTER_SHELL = (
    "import fcntl, os, signal, sys, termios\n"
    "fcntl.ioctl(0, termios.TIOCSCTTY, 0)\n"
    "signal.signal(signal.SIGINT, signal.SIG_DFL)\n"
    "signal.signal(signal.SIGQUIT, signal.SIG_DFL)\n"
    "os.execv(sys.argv[1], sys.argv[1:])\n"
)


def terminal_environment(shell: str) -> dict[str, str]:
    env = {key: os.environ[key] for key in _KEPT_ENV if key in os.environ}
    env.update({"SHELL": shell, "TERM": "xterm-256color", "COLORTERM": "truecolor", "TERM_PROGRAM": "Wright"})
    env.setdefault("LANG", "en_US.UTF-8")
    return env


def _login_shell() -> str:
    shell = os.environ.get("SHELL", "")
    if shell and os.path.isabs(shell) and os.access(shell, os.X_OK):
        return shell
    for candidate in ("/bin/zsh", "/bin/bash", "/bin/sh"):
        if os.access(candidate, os.X_OK):
            return candidate
    raise TerminalUnavailable("no login shell was found")


class PtyTerminal:
    def __init__(self, process: subprocess.Popen[bytes], fd: int, shell: str) -> None:
        self._process = process
        self._fd = fd
        self._shell = shell
        self._closed = False
        self._lock = threading.Lock()
        # Held while the descriptor is used or closed: once closed, its number may name another file.
        self._using = threading.Lock()

    @property
    def shell(self) -> str:
        return self._shell

    def read(self, timeout: float) -> bytes | None:
        if self._closed:
            return None
        try:
            ready, _, _ = select.select([self._fd], [], [], timeout)
            if not ready:
                return b""
            with self._using:
                if self._closed:
                    return None
                data = os.read(self._fd, _READ_CHUNK)
        except (OSError, ValueError):
            # Linux reports EIO once the shell side has closed; a closed fd ends the read too.
            return None
        return data or None

    def write(self, data: bytes) -> None:
        with self._using:
            if self._closed:
                return
            # A write waits while the program does not read, which must not hold up reading or closing.
            own = os.dup(self._fd)
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(own, view):]
        finally:
            os.close(own)

    def resize(self, cols: int, rows: int) -> None:
        with self._using:
            if self._closed:
                return
            fcntl.ioctl(self._fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def exit_code(self) -> int | None:
        return self._process.poll()

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            # Close our end first: an exiting shell waits for unread output to drain, and
            # closing the master discards that output and hangs up the session.
            with self._using:
                self._closed = True
                try:
                    os.close(self._fd)
                except OSError:
                    pass
            if self._process.poll() is None:
                # The shell leads its own session, so the group holds what it started.
                self._signal(signal.SIGHUP)
                deadline = time.monotonic() + _CLOSE_GRACE_SECONDS
                while self._process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                if self._process.poll() is None:
                    self._signal(signal.SIGKILL)
                    try:
                        self._process.wait(timeout=_CLOSE_GRACE_SECONDS)
                    except subprocess.TimeoutExpired:
                        pass  # Leaves a zombie rather than hanging the server; poll() reaps it later.

    def _signal(self, number: int) -> None:
        # Popen has not reaped the shell yet, so its pid cannot have been reused.
        try:
            os.killpg(self._process.pid, number)
        except (ProcessLookupError, PermissionError):
            pass


class PtyTerminalLauncher:
    def __init__(self, integration: ShellIntegration | None = None) -> None:
        self._integration = integration or ShellIntegration()

    def unavailable_reason(self) -> str | None:
        if termios is None or sys.platform == "win32":
            return "Interactive terminals need macOS or Linux."
        return None

    def spawn(self, cwd: Path, cols: int, rows: int) -> PtyTerminal:
        reason = self.unavailable_reason()
        if reason:
            raise TerminalUnavailable(reason)
        if not cwd.is_dir():
            raise TerminalUnavailable(f"{cwd} is not a directory")
        shell = _login_shell()
        env = terminal_environment(shell)
        launch = self._integration.launch(shell, dict(os.environ))
        env.update(launch.env)
        fd, follower = os.openpty()
        try:
            process = subprocess.Popen(
                [sys.executable, "-I", "-c", _ENTER_SHELL, *launch.argv],
                cwd=cwd, env=env, stdin=follower, stdout=follower, stderr=follower,
                start_new_session=True, close_fds=True,
            )
        except OSError as exc:
            os.close(fd)
            raise TerminalUnavailable(str(exc)) from exc
        finally:
            os.close(follower)
        terminal = PtyTerminal(process, fd, shell)
        terminal.resize(cols, rows)
        return terminal


__all__ = ["PtyTerminal", "PtyTerminalLauncher", "terminal_environment"]
