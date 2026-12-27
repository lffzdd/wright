"""Opening a file on the person's own desktop, outside Wright."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


class FileOpenError(RuntimeError):
    """This machine has no way to open the file, or the opener refused."""


@dataclass(frozen=True)
class EditorDetection:
    """Code editors found on this machine, and which one the current or automatic choice uses."""

    resolved: str | None
    auto: str | None
    installed: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {"resolved": self.resolved, "auto": self.auto, "installed": list(self.installed)}


class IFileOpener(Protocol):
    def open_text(self, path: Path) -> None:
        """Opens an existing file in the default text editor."""
        ...

    def open_at(self, path: Path, *, folder: Path, line: int | None, editor: str) -> str | None:
        """Opens a file of the project ``folder`` in a code editor, at ``line``. The file is never run.

        ``editor`` is a value of the ``ui.file_editor`` setting. Returns the matched editor key, or
        ``None`` when falling back to the operating system's default text program.
        """
        ...

    def detect_editors(self, editor: str) -> EditorDetection:
        """Detects installed code editors and resolves which one ``editor`` (and ``auto``) would launch."""
        ...

    def show_folder(self, path: Path) -> None:
        """Opens an existing folder in the file manager."""
        ...
