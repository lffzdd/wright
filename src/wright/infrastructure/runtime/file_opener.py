"""Opens files with the desktop's own programs: ``open`` on macOS,
``xdg-open`` on Linux and the file association on Windows.

The path is passed as one argument, never through a shell.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from ...domain.gateway.file_opener import FileOpenError


class SystemFileOpener:
    def open_text(self, path: Path) -> None:
        if sys.platform == "darwin":
            # -t: the default text editor, so .env and similar files open too.
            self._run(["open", "-t", str(path)])
        else:
            self._open(path)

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
                start_new_session=True,
            )
        except OSError as exc:
            raise FileOpenError(str(exc)) from exc


__all__ = ["SystemFileOpener"]
