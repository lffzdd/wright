"""Opening a file on the person's own desktop, outside Wright."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol


class FileOpenError(RuntimeError):
    """This machine has no way to open the file, or the opener refused."""


class IFileOpener(Protocol):
    def open_text(self, path: Path) -> None:
        """Opens an existing file in the default text editor."""
        ...

    def open_at(self, path: Path, *, folder: Path, line: int | None, editor: str) -> None:
        """Opens a file of the project ``folder`` in a code editor, at ``line``. The file is never run.

        ``editor`` is a value of the ``ui.file_editor`` setting.
        """
        ...

    def show_folder(self, path: Path) -> None:
        """Opens an existing folder in the file manager."""
        ...
