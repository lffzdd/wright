"""Paths the way the file system itself spells them.

macOS finds ``.env`` under ``.ENV`` as well, and an accented letter in either of
its two Unicode forms. Permission rules compare text, so a path has to be in its
one stored spelling before it is compared; otherwise another spelling of a
protected file would pass as a different file.

Windows does this in ``Path.resolve``. Linux file systems normally tell such
names apart, so there is nothing to do.
"""

from __future__ import annotations

import ctypes
import errno
import os
import stat
import sys
import unicodedata
from functools import lru_cache
from pathlib import Path

FOLDS_NAMES = sys.platform == "darwin"

_NAME, _KIND = 0x1, 0x8  # ATTR_CMN_NAME, ATTR_CMN_OBJTYPE
_LINK = 5  # VLNK
_NO_FOLLOW = 1
_BUFFER = 1_100  # a name has at most 255 characters


class _Wanted(ctypes.Structure):
    _fields_ = [("count", ctypes.c_ushort), ("reserved", ctypes.c_uint16), *(
        (name, ctypes.c_uint32) for name in ("common", "volume", "directory", "file", "fork"))]


@lru_cache(maxsize=1)
def _getattrlist():
    function = ctypes.CDLL(None, use_errno=True).getattrlist
    function.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_ulong]
    function.restype = ctypes.c_int
    return function, _Wanted(5, 0, _NAME | _KIND, 0, 0, 0, 0)


def stored(path: str) -> tuple[bool, str | None]:
    """Whether the last part of ``path`` is a link, and its stored name if the file system tells.

    Raises OSError like ``os.lstat``, which this replaces with a single look at the disk.
    """
    if FOLDS_NAMES:
        if "\0" in path:
            raise ValueError("embedded null character")
        function, wanted = _getattrlist()
        buffer = ctypes.create_string_buffer(_BUFFER)
        if function(os.fsencode(path), ctypes.byref(wanted), buffer, _BUFFER, _NO_FOLLOW) == 0:
            data = buffer.raw
            start = 4 + int.from_bytes(data[4:8], "little", signed=True)
            length = int.from_bytes(data[8:12], "little")
            name = os.fsdecode(data[start:start + length].split(b"\0", 1)[0])
            return int.from_bytes(data[12:16], "little") == _LINK, name or None
        code = ctypes.get_errno()
        if code in (errno.ENOENT, errno.ENOTDIR):
            raise OSError(code, os.strerror(code), path)
        # Some network file systems cannot say.
    return stat.S_ISLNK(os.lstat(path).st_mode), None


def alike(name: str) -> str:
    """The same text for every spelling macOS takes for one name."""
    return name.lower() if name.isascii() else unicodedata.normalize("NFD", unicodedata.normalize("NFD", name).casefold())


def is_true_name(path: str, name: str | None) -> bool:
    """Whether the last part of ``path`` is spelled as in its folder. ``name`` is what ``stored`` gave."""
    return name is None or path == "/" or path.rpartition("/")[2] == name or _spelling(path, name) is None


def _spelling(path: str, name: str) -> str | None:
    """The spelling in the folder where it differs from the one in ``path``.

    A hard link may be reported under its other name, and the root of a volume
    under the name of the volume, so the folder has the last word.
    """
    folder, _, given = path.rpartition("/")
    try:
        names = set(os.listdir(folder or "/"))
    except OSError:
        return name if alike(name) == alike(given) else None
    if given in names:
        return None
    if name in names:
        return name
    return next((item for item in sorted(names) if alike(item) == alike(given)), None)


def true_path(path: Path) -> Path:
    """An absolute path without links, spelled as it is stored. A part that does not exist stays as it is."""
    if not FOLDS_NAMES or not path.is_absolute():
        return path
    found = ""
    parts = path.parts[1:]
    for number, part in enumerate(parts):
        candidate = f"{found}/{part}"
        try:
            _, name = stored(candidate)
        except (OSError, ValueError):
            return Path("/", found, *parts[number:])
        if name is not None and name != part:
            candidate = f"{found}/{_spelling(candidate, name) or part}"
        found = candidate
    return Path(found or "/")


def resolved(path: Path | str) -> Path:
    """The one absolute path of a file or folder that the user or a setting names."""
    return true_path(Path(path).expanduser().resolve())


__all__ = ["FOLDS_NAMES", "alike", "is_true_name", "resolved", "stored", "true_path"]
