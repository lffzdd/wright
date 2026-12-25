"""What each file held when it was last read, so an unchanged file is not read again.

The change journal compares every file in the execution directory before and
after each shell command. In a large repository reading them all took longer
than the command. A file is taken as unchanged only while its inode, size,
mode and both timestamps are the same, like Git's index. The change time is
part of that because a program cannot set it back.
"""

from __future__ import annotations

import os
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

# File bytes kept between commands, over all directories. A file whose bytes
# are not kept is read again before each command, so that it can be undone.
MAX_KEPT_BYTES = 128 * 1024 * 1024
MAX_ROOTS = 8
# A second change within one tick of the file system's clock leaves the same
# timestamps. FAT ticks every two seconds; the rest are finer.
SETTLED_NS = 3_000_000_000
# st_ctime is the creation time on Windows, so nothing there proves a file unchanged.
TRUSTS_TIMESTAMPS = os.name != "nt"

Signature = tuple[int, int, int, int, int, int]


def signature(info: os.stat_result) -> Signature:
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns


class KnownFiles:
    """One directory's files. Entries are dropped when a scan no longer lists the path."""

    def __init__(self) -> None:
        self.entries: dict[str, tuple[Signature, dict[str, Any]]] = {}
        self.kept_bytes = 0

    def look_up(self, path: str, found: Signature) -> dict[str, Any] | None:
        entry = self.entries.get(path)
        return entry[1] if entry is not None and entry[0] == found else None

    def replace(self, seen: dict[str, tuple[Signature, dict[str, Any]]], *, allowance: int) -> None:
        kept = 0
        entries: dict[str, tuple[Signature, dict[str, Any]]] = {}
        for path, (sign, info) in seen.items():
            data = info.get("bytes")
            if data is not None:
                if kept + len(data) <= allowance:
                    kept += len(data)
                else:
                    info = {**info, "bytes": None, "bytes_dropped": True}
            entries[path] = (sign, info)
        self.entries, self.kept_bytes = entries, kept


_GUARD = threading.Lock()
_ROOTS: OrderedDict[Path, KnownFiles] = OrderedDict()


def scan(
    root: Path,
    paths: Iterable[str],
    read: Callable[[str], dict[str, Any]],
    *,
    before: dict[str, dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """``read(path)`` for every path, skipping files known to be unchanged.

    ``read`` stays responsible for refusing unsafe paths; a path reached
    through a symbolic link is always given to it. ``before`` is an earlier
    scan to compare with: a file it already describes needs no bytes.
    """
    with _GUARD:
        known = _ROOTS.setdefault(root, KnownFiles())
        _ROOTS.move_to_end(root)
    plain_folders: dict[str, bool] = {"": True}
    seen: dict[str, tuple[Signature, dict[str, Any]]] = {}
    result: dict[str, dict[str, Any]] = {}
    for path in paths:
        found = _plain_file(root, path, plain_folders)
        info = known.look_up(path, found) if found is not None else None
        if info is not None and info.get("bytes_dropped") and not _describes(before, path, info):
            info = None
        if info is None:
            started = time.time_ns()
            info = read(path)
            # The same before and after the read, and old enough that a later change must show.
            if (
                found is None or info.get("sha256") is None
                or _plain_file(root, path, {"": True}) != found
                or max(found[4], found[5]) > started - SETTLED_NS
            ):
                found = None
        if found is not None:
            seen[path] = (found, info)
        result[path] = info
    with _GUARD:
        # Directories used longest ago make room first.
        others = [key for key, other in _ROOTS.items() if other is not known]
        elsewhere = sum(_ROOTS[key].kept_bytes for key in others)
        wanted = _size(seen)
        for key in others:
            if elsewhere + wanted <= MAX_KEPT_BYTES and len(_ROOTS) <= MAX_ROOTS:
                break
            elsewhere -= _ROOTS.pop(key).kept_bytes
        known.replace(seen, allowance=MAX_KEPT_BYTES - elsewhere)
    return result


def _size(seen: dict[str, tuple[Signature, dict[str, Any]]]) -> int:
    return sum(len(info.get("bytes") or b"") for _, info in seen.values())


def _describes(before: dict[str, dict[str, Any]] | None, path: str, info: dict[str, Any]) -> bool:
    old = before.get(path) if before is not None else None
    return old is not None and old.get("sha256") == info["sha256"] and old.get("mode") == info["mode"]


def _plain_file(root: Path, path: str, plain_folders: dict[str, bool]) -> Signature | None:
    """The signature of a regular file with no symbolic link on the way; None leaves it to ``read``."""
    if not TRUSTS_TIMESTAMPS:
        return None
    folder = path.rpartition("/")[0]
    if not _is_plain_folder(root, folder, plain_folders):
        return None
    try:
        info = os.lstat(f"{root}/{path}")
    except (OSError, ValueError):
        return None
    return signature(info) if (info.st_mode & 0o170000) == 0o100000 else None


def _is_plain_folder(root: Path, folder: str, checked: dict[str, bool]) -> bool:
    known = checked.get(folder)
    if known is None:
        try:
            plain = (os.lstat(f"{root}/{folder}").st_mode & 0o170000) == 0o040000
        except (OSError, ValueError):
            plain = False
        known = checked[folder] = plain and _is_plain_folder(root, folder.rpartition("/")[0], checked)
    return known


__all__ = ["scan"]
