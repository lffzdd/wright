"""Tool results too large for the conversation, saved where the model can read them in parts.

They go in the session's temporary folder (``core/temp_files.py``): file tools
and commands of that session read it without asking, other sessions cannot, and
it is deleted with the session. Commands may write there as well, so Wright only
creates new files under random names, which never follows a planted link.
"""

from __future__ import annotations

import os
import re
import stat
import tempfile
from pathlib import Path

PREFIX = "mcp-result-"
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_FOLDER_BYTES = 256 * 1024 * 1024
# One result of many small attachments must not fill the folder with files.
MAX_FILES_PER_RESULT = 20
# About 5,000 tokens of a saved result are shown; the rest is one read away.
SHOWN_HEAD_CHARS = 16_000
SHOWN_TAIL_CHARS = 4_000


class SavedResults:
    """The files of one tool result. ``save_*`` raise OSError when a file cannot be kept."""

    def __init__(self, folder: Path, label: str) -> None:
        self.folder = folder
        self.paths: list[Path] = []
        self._label = re.sub(r"[^A-Za-z0-9_-]+", "-", label).strip("-")[:40] or "tool"

    def save_text(self, text: str, suffix: str = ".txt") -> tuple[Path, int]:
        """The file, and how many characters of the text are in it."""
        data = text.encode("utf-8", "replace")
        if len(data) > MAX_FILE_BYTES:
            text = data[:MAX_FILE_BYTES].decode("utf-8", "ignore")
            data = text.encode("utf-8")
        return self.save_bytes(data, suffix), len(text)

    def save_bytes(self, data: bytes, suffix: str) -> Path:
        if len(data) > MAX_FILE_BYTES:
            raise OSError(f"it is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB")
        if len(self.paths) >= MAX_FILES_PER_RESULT:
            raise OSError(f"one result can save {MAX_FILES_PER_RESULT} files")
        self._make_room(len(data))
        # Mode 0600, and never an existing file or link.
        descriptor, name = tempfile.mkstemp(prefix=f"{PREFIX}{self._label}-", suffix=suffix, dir=self.folder)
        try:
            with os.fdopen(descriptor, "wb") as target:
                target.write(data)
                target.flush()
                os.fsync(target.fileno())
        except BaseException:
            Path(name).unlink(missing_ok=True)
            raise
        self.paths.append(Path(name))
        return self.paths[-1]

    def _make_room(self, size: int) -> None:
        """Remove the oldest saved results of the session, but none of this one."""
        found = []
        for path, info in _saved(self.folder):
            size += info.st_size
            if path not in self.paths:
                found.append((info.st_mtime_ns, path, info.st_size))
        for _, path, freed in sorted(found):
            if size <= MAX_FOLDER_BYTES:
                return
            path.unlink(missing_ok=True)
            size -= freed
        if size > MAX_FOLDER_BYTES:
            raise OSError("the result is larger than the space for saved results")


def _saved(folder: Path) -> list[tuple[Path, os.stat_result]]:
    found = []
    for path in folder.glob(f"{PREFIX}*"):
        try:
            info = path.lstat()
        except OSError:
            continue  # another call of this session removed it
        if not stat.S_ISDIR(info.st_mode):
            found.append((path, info))
    return found


def discard_saved_results(folder: Path) -> None:
    """For a session that leaves nothing behind."""
    for path, _ in _saved(folder):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            continue  # still open on Windows; pruned with the folder later


__all__ = ["SHOWN_HEAD_CHARS", "SHOWN_TAIL_CHARS", "SavedResults", "discard_saved_results"]
