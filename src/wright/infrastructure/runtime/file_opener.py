"""Opens files with the desktop's own programs: ``open`` on macOS,
``xdg-open`` on Linux and the file association on Windows.

The path is passed as one argument, never through a shell.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from ...domain.gateway.file_opener import EditorDetection, FileOpenError
from .host import person_environment

# Setting value -> the command, and where a macOS app keeps it when it was never put on the PATH.
_EDITORS = {
    "vscode": ("code", "Visual Studio Code.app/Contents/Resources/app/bin/code"),
    "cursor": ("cursor", "Cursor.app/Contents/Resources/app/bin/cursor"),
    "windsurf": ("windsurf", "Windsurf.app/Contents/Resources/app/bin/windsurf"),
    "zed": ("zed", "Zed.app/Contents/MacOS/cli"),
    "sublime": ("subl", "Sublime Text.app/Contents/SharedSupport/bin/subl"),
}
# These share VS Code's command line, which also opens the project around the file.
_LIKE_VSCODE = {"vscode", "cursor", "windsurf"}


class SystemFileOpener:
    def open_text(self, path: Path) -> None:
        if sys.platform == "darwin":
            # -t: the default text editor, so .env and similar files open too.
            self._run(["open", "-t", str(path)])
        else:
            self._open(path)

    def open_at(self, path: Path, *, folder: Path, line: int | None, editor: str) -> str | None:
        chosen = [editor] if editor in _EDITORS else _editor_order()
        for name in chosen:
            if (command := _command(name)) is None:
                continue
            place = f"{path}:{line}" if line else str(path)
            self._run([command, str(folder), "--goto", place] if name in _LIKE_VSCODE else [command, place])
            return name
        if editor in _EDITORS:
            raise FileOpenError(f"{_EDITORS[editor][0]} is not installed")
        # What a system opens by a file's type may run it, so only a program for text comes next.
        if sys.platform == "darwin":
            self.open_text(path)
            return None
        elif sys.platform == "win32":
            self._run(["notepad.exe", str(path)])
            return None
        else:
            raise FileOpenError(f"none of these editors is installed: {', '.join(name for name, _ in _EDITORS.values())}")

    def detect_editors(self, editor: str) -> EditorDetection:
        installed = tuple(name for name in _EDITORS if _command(name) is not None)
        installed_set = frozenset(installed)
        auto = next((name for name in _editor_order() if name in installed_set), None)
        resolved = (editor if editor in installed_set else None) if editor in _EDITORS else auto
        return EditorDetection(resolved=resolved, auto=auto, installed=installed)

    def show_folder(self, path: Path) -> None:
        if sys.platform == "darwin":
            self._run(["open", str(path)])
        else:
            self._open(path)

    def _open(self, path: Path) -> None:
        if sys.platform == "win32":
            try:
                os.startfile(str(path))  # type: ignore[attr-defined]
            except OSError as exc:
                raise FileOpenError(str(exc)) from exc
            return
        if shutil.which("xdg-open") is None:
            raise FileOpenError("xdg-open is not installed")
        self._run(["xdg-open", str(path)])

    @staticmethod
    def _run(command: list[str]) -> None:
        try:
            # Started and left alone: the editor may stay open long after this request.
            subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True, env=person_environment(),
            )
        except OSError as exc:
            raise FileOpenError(str(exc)) from exc


def _editor_order() -> list[str]:
    """The person's own editor first, when it is one with a window."""
    environment = person_environment()
    try:
        own = shlex.split(environment.get("VISUAL") or environment.get("EDITOR") or "", posix=os.name != "nt")
    except ValueError:
        own = []
    program = Path(own[0].strip('"')).stem.lower() if own else ""
    return sorted(_EDITORS, key=lambda name: _EDITORS[name][0] != program)


def _command(editor: str) -> str | None:
    command, bundled = _EDITORS[editor]
    if found := shutil.which(command):
        return found
    if sys.platform == "darwin":
        for applications in (Path("/Applications"), Path.home() / "Applications"):
            if (inside := applications / bundled).is_file():
                return str(inside)
    return None


__all__ = ["SystemFileOpener"]
