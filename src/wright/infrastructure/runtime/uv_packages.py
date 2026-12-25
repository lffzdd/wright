"""The packages that the user's uv downloaded before, for a project's sandboxed commands.

Commands cannot write to the user's cache, and uv installs from links only when it can clone.
So the project gets clones: on APFS they take no time and no space, and what a command does
to them stays with the project. Elsewhere there is no such copy, and uv downloads.
"""

from __future__ import annotations

import ctypes
import errno
import os
import re
import sys
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

_NAMES_UV = re.compile(r"(?<![\w.-])uvx?(?![\w.-])")
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_LOCKED = re.compile(r'^name = "([^"]+)"\nversion = "([^"]+)"', re.MULTILINE)
_NEEDS = re.compile(r"^Requires-Dist: *([A-Za-z0-9][A-Za-z0-9._-]*)([^\n]*)", re.MULTILINE)
_FILES = ("pyproject.toml", "requirements.txt", "requirements-dev.txt", "uv.lock")
_LONGEST_FILE = 5_000_000
_AT_FDCWD, _CLONE_NOFOLLOW = -2, 1


def uses_uv(command: str) -> bool:
    return _NAMES_UV.search(command) is not None


def user_cache() -> Path:
    named = os.environ.get("UV_CACHE_DIR")
    return Path(named) if named else Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "uv"


@lru_cache(maxsize=1)
def _clone_function():
    if sys.platform != "darwin":
        return None
    function = ctypes.CDLL(None, use_errno=True).clonefileat
    function.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
    return function


def clone(source: Path, folder: int, name: str) -> None:
    """Under another name first, so that nobody sees half of it. What is there stays."""
    new = f".tmp-{uuid4().hex}"
    if _clone_function()(_AT_FDCWD, os.fsencode(source), folder, os.fsencode(new), _CLONE_NOFOLLOW) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(source))
    try:
        os.rename(new, name, src_dir_fd=folder, dst_dir_fd=folder)
    except OSError as exc:
        if exc.errno not in {errno.EEXIST, errno.ENOTEMPTY, errno.EISDIR, errno.ENOTDIR}:
            raise


def _normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _wanted(command: str, folders: Iterable[Path]) -> tuple[set[str], dict[str, str]]:
    """Every word that may name a package, and the versions a lock file fixes."""
    words, locked = {_normal(word) for word in _WORD.findall(command)}, {}
    for folder in dict.fromkeys(folders):
        for name in _FILES:
            try:
                if (path := folder / name).stat().st_size > _LONGEST_FILE:
                    continue
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            if name == "uv.lock":
                locked.update((_normal(package), version) for package, version in _LOCKED.findall(text))
            else:
                words.update(_normal(word) for word in _WORD.findall(text))
    return words | set(locked), locked


def _wheels(package: Path, version: str) -> dict[str, Path]:
    """The unpacked wheels of ``version``, or for each kind of Python the one that came last: name -> folder."""
    found = []
    try:
        for entry in os.scandir(package):
            if entry.is_symlink():
                target = Path(os.path.normpath(package / os.readlink(entry.path)))
                if target.parent.parent == package.parent.parent.parent and target.is_dir():
                    found.append((entry.stat(follow_symlinks=False).st_mtime, entry.name, target))
    except OSError:
        return {}
    if version:
        return {name: target for _, name, target in found if name.split("-", 1)[0] == version}
    # A name is its version, then what it is for, such as ``cp312-cp312-macosx_11_0_arm64``.
    last = {name.partition("-")[2]: (name, target) for _, name, target in sorted(found)}
    return dict(last.values())


def _needs(unpacked: Path) -> set[str]:
    for metadata in unpacked.glob("*.dist-info/METADATA"):
        try:
            head = metadata.read_text(encoding="utf-8", errors="replace").split("\n\n", 1)[0]
        except OSError:
            continue
        return {_normal(name) for name, rest in _NEEDS.findall(head) if "extra ==" not in rest}
    return set()


def packages_for(command: str, folders: Iterable[Path], cache: Path) -> dict[Path, dict[str, Path]]:
    """What the command may install from ``cache``, with all that needs: the folder of a package -> its wheels.

    Any word may be a package. One too many costs nothing, and one too few is downloaded.
    """
    index = max(cache.glob("wheels-v*/pypi"), key=lambda path: int(path.parent.name[8:]), default=None)
    if index is None or _clone_function() is None:
        return {}
    waiting, locked = _wanted(command, folders)
    chosen: dict[Path, dict[str, Path]] = {}
    seen: set[str] = set()
    while waiting:
        name = waiting.pop()
        seen.add(name)
        if wheels := _wheels(index / name, locked.get(name, "")):
            chosen[index / name] = wheels
            for unpacked in wheels.values():
                waiting |= _needs(unpacked) - seen
    return chosen


__all__ = ["clone", "packages_for", "user_cache", "uses_uv"]
