"""Run one fixed program on the host, without a terminal, and stop it on request."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from ...domain.model.publication import PublicationError
from ..runtime.process_group import OwnedProcessGroup

_SECRET_NAME = re.compile(r"(?i)token|password|secret|api_?key")
_CONTROL = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|[\x00-\x08\x0b-\x1f\x7f-\x9f]")


class Interrupted(PublicationError):
    """Stopped while running, so what it did up to then is unknown."""


@dataclass(frozen=True)
class Completed:
    code: int
    out: str
    err: str


def trusted_path(environ: Mapping[str, str], roots: tuple[Path, ...]) -> str:
    """``PATH`` without entries the session can write, such as an activated project venv."""
    kept = []
    for entry in environ.get("PATH", "").split(os.pathsep):
        if not entry or not Path(entry).is_absolute():
            continue
        places = (Path(os.path.abspath(entry)), Path(entry).resolve())
        if not any(place.is_relative_to(root) for place in places for root in roots):
            kept.append(entry)
    return os.pathsep.join(kept)


def find_program(name: str, path: str, roots: tuple[Path, ...]) -> str | None:
    found = shutil.which(name, path=path)
    if found is None or any(Path(found).resolve().is_relative_to(root) for root in roots):
        return None
    return found


def readable(text: str, environ: Mapping[str, str], limit: int = 2000) -> str:
    """The end of a program's output, without control characters or known secrets."""
    for name, value in environ.items():
        if _SECRET_NAME.search(name) and len(value) >= 8:
            text = text.replace(value, "***")
    return _CONTROL.sub("", text).strip()[-limit:]


def stop_program(process: subprocess.Popen) -> None:
    """End the program and whatever it started, such as ssh."""
    try:
        if os.name != "nt" and OwnedProcessGroup(process.pid, reap=process.poll).terminate():
            return
    except RuntimeError:
        pass  # It ended just now.
    process.kill()


def run(argv: list[str], *, env: dict[str, str], cwd: Path, stdin: str = "", timeout: float = 60,
        cancelled: Callable[[], bool] = lambda: False) -> Completed:
    # A new session has no controlling terminal, so ssh and git cannot stop to ask for a password.
    try:
        process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, start_new_session=True)
    except OSError as exc:
        raise PublicationError(f"{Path(argv[0]).name} could not be started: {exc.strerror or 'unknown error'}") from exc
    output: list[bytes] = []
    reader = threading.Thread(target=lambda: output.extend(process.communicate(stdin.encode())), daemon=True)
    reader.start()
    deadline = time.monotonic() + timeout
    while reader.is_alive():
        reader.join(0.05)
        if reader.is_alive() and (cancelled() or time.monotonic() > deadline):
            stop_program(process)
            reader.join(5)
            raise Interrupted(f"{Path(argv[0]).name} was stopped before it finished")
    out, err = output or (b"", b"")
    return Completed(process.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"))


__all__ = ["Completed", "Interrupted", "find_program", "readable", "run", "stop_program", "trusted_path"]
