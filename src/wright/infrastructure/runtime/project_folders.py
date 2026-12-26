"""What a command names, read from the project before the command runs."""

from __future__ import annotations

import re
import stat
from collections.abc import Iterable
from pathlib import Path

_PATH = re.compile(r"/?[\w.@+-][\w.@+/-]*")
_MOST_WORDS, _MOST_FOLDERS = 200, 8
_LONGEST_FILE = 10_000_000


def folders_of(command: str, folders: Iterable[Path]) -> tuple[Path, ...]:
    """``folders``, and those in them that the command names, as in ``cd web && npm ci``."""
    starts = tuple(dict.fromkeys(folders))
    named = (
        folder / word for word in dict.fromkeys(_PATH.findall(command)[:_MOST_WORDS]) if word.strip("./") for folder in starts
    )
    return tuple(dict.fromkeys((*starts, *(path for path in named if path.is_dir()))))[:len(starts) + _MOST_FOLDERS]


def project_text(path: Path) -> str:
    """The text of a file, or nothing when it is none that can be read at once."""
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > _LONGEST_FILE:
            return ""
        return path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return ""


__all__ = ["folders_of", "project_text"]
