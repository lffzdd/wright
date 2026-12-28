"""Starting Wright once more, apart from this process and its terminal."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

_started_with = dict(os.environ)


def remember_environment() -> None:
    """Keep what the person's shell had: a project's ``.env`` is loaded later and belongs to that project only."""
    _started_with.clear()
    _started_with.update(os.environ)


def own_command() -> list[str]:
    """What starts this Wright again, from any folder."""
    script = Path(sys.argv[0])
    if script.suffix != ".py" and script.is_file():
        return [sys.executable, str(script.resolve())]
    installed = shutil.which("wright", path=str(Path(sys.executable).parent))
    return [sys.executable, installed] if installed else [sys.executable, "-m", "wright.main"]


def spawn(arguments: list[str], cwd: Path, *, extra: Mapping[str, str] | None = None, pass_fds: tuple[int, ...] = ()) -> subprocess.Popen:
    """A process of its own session, without a terminal. What it has to say goes to the log file."""
    return subprocess.Popen(
        [*own_command(), *arguments], cwd=cwd, env={**_started_with, **(extra or {})}, start_new_session=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, pass_fds=pass_fds,
    )


__all__ = ["own_command", "remember_environment", "spawn"]
