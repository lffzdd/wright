"""The interactive terminal the Web console opens for the user.

A user terminal is the person's own shell, not a tool the agent can call: it
runs as the current account, outside the agent's sandbox and approvals.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol


class TerminalUnavailable(RuntimeError):
    """This platform or setup cannot open an interactive terminal."""


class ITerminalProcess(Protocol):
    @property
    def shell(self) -> str: ...

    def read(self, timeout: float) -> bytes | None:
        """Waits up to ``timeout`` seconds; ``b""`` when nothing arrived, ``None`` once the output has closed."""
        ...

    def write(self, data: bytes) -> None: ...

    def resize(self, cols: int, rows: int) -> None: ...

    def exit_code(self) -> int | None:
        """The exit status once the shell has ended, else ``None``."""
        ...

    def close(self) -> None:
        """Ends the shell and everything it started; safe to call more than once."""
        ...


class ITerminalLauncher(Protocol):
    def unavailable_reason(self) -> str | None:
        """Why no terminal can be opened here, or ``None`` when one can."""
        ...

    def spawn(self, cwd: Path, cols: int, rows: int) -> ITerminalProcess:
        """Starts the user's login shell in ``cwd``; raises ``TerminalUnavailable``."""
        ...
