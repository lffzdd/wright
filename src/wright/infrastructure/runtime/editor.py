"""The person's own editor, for a message that has outgrown the input box."""

from __future__ import annotations

import os
import shlex
import shutil
import signal
import subprocess
import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

from ...core.temp_files import private_directory
from ...domain.gateway.runtime_types import EditorUnavailable
from .host import person_environment

# Editors with a window of their own return at once unless told to wait.
_WINDOWED = {"code", "code-insiders", "codium", "cursor", "windsurf", "zed", "subl", "mate"}


def edit_text(text: str) -> str | None:
    """Open ``text`` in the editor and return what was saved, or None when the editor gave up on it.

    The caller hands over the terminal first. Raises EditorUnavailable when no editor starts.
    """
    environment = person_environment()
    command = _editor_command(environment)
    folder = private_directory("message-")
    path = folder / "message.md"
    try:
        path.write_text(f"{text}\n" if text else "", encoding="utf-8")
        try:
            with _interrupts_left_to_the_editor():
                code = subprocess.run([*command, str(path)], env=environment, check=False).returncode
        except OSError as exc:
            raise EditorUnavailable(command[0]) from exc
        if code != 0:
            return None
        # Editors end the last line with a break that nobody typed.
        return path.read_text(encoding="utf-8-sig", errors="replace").rstrip("\n")
    except FileNotFoundError:
        return None  # the file was deleted in the editor
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _editor_command(environment: Mapping[str, str]) -> list[str]:
    chosen = (environment.get("VISUAL") or environment.get("EDITOR") or "").strip()
    if not chosen:
        usual = ("notepad",) if os.name == "nt" else ("nano", "vim", "vi")
        found = next((path for name in usual if (path := shutil.which(name))), None)
        if found is None:
            raise EditorUnavailable(usual[0])
        return [found]
    try:
        program, *arguments = _split(chosen)
    except ValueError as exc:
        raise EditorUnavailable(chosen) from exc
    if Path(program).stem.lower() in _WINDOWED and not {"-w", "--wait"} & set(arguments):
        arguments.append("--wait")
    # On Windows ``code`` is a .cmd file, which only its full name starts.
    return [shutil.which(program) or program, *arguments]


def _split(command: str) -> list[str]:
    if os.name != "nt":
        return shlex.split(command)
    if Path(command).is_file():
        return [command]
    return [part.strip('"') for part in shlex.split(command, posix=False)]


@contextmanager
def _interrupts_left_to_the_editor() -> Iterator[None]:
    """Ctrl+C reaches every program of the terminal; it is meant for the editor, not for Wright."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = signal.signal(signal.SIGINT, lambda *_: None)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, previous)
