"""Small JSON files that hold what the user chose, changed by several processes."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from typing import Any

from .file_lock import FileLock
from .logger import get_logger
from .open_files import once_free

logger = get_logger(__name__)
_LOCK = threading.RLock()


@contextmanager
def changing_json(target: Path) -> Iterator[dict[str, Any]]:
    """The object in the file, to be changed in place and written back; one change at a time.

    What is written takes the place of all that was there. So a file that cannot
    be read now, with too many files open for instance, ends the change with an
    OSError, and one that holds no JSON object is kept as ``<name>.unreadable``.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK, FileLock(target.with_name(f"{target.name}.lock")):
        data = _load(target)
        before = deepcopy(data)
        yield data
        if data != before:
            replace_text(target, json.dumps(data, ensure_ascii=False, indent=2) + "\n", mode=0o600)


def _load(target: Path) -> dict[str, Any]:
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except FileNotFoundError:
        return {}
    except ValueError:  # neither JSON nor text
        pass
    aside = target.with_name(f"{target.name}.unreadable")
    logger.warning("%s is damaged and was moved to %s", target, aside)
    target.replace(aside)
    return {}


def replace_text(target: Path, text: str, *, mode: int) -> None:
    """Write ``text`` to a temporary file beside ``target`` and move it into place."""
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        # Windows refuses while somebody reads the file, which is over in a moment.
        once_free(lambda: os.replace(temporary, target))
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


__all__ = ["changing_json", "replace_text"]
