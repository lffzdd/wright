"""Where Wright keeps temporary files, its own and each session's.

``private_directory`` holds what Wright itself runs or trusts, such as launch
scripts and logs, so it must stay out of reach of sandboxed commands. They may
write to the shared ``/tmp``; Wright's folder is therefore never inside it when
another place exists.

A session's folder is the ``TMPDIR`` of its commands, and programs such as tsx,
PostgreSQL and gpg-agent put sockets there. A socket's path has at most 103
characters on macOS, whose own temporary folder uses up half of them.
"""

from __future__ import annotations

import hashlib
import os
import stat
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .remove_tree import remove_tree

_UNUSED_SECONDS = 7 * 24 * 3600
# Windows does not tell which process still runs, and one may run for long.
_LEFT_BEHIND_SECONDS = (30 if sys.platform == "win32" else 1) * 24 * 3600
_DARWIN_USER_TEMP_DIR = 65537  # _CS_DARWIN_USER_TEMP_DIR, which Python has no name for
_lock = threading.Lock()
_fallbacks: dict[Path, Path] = {}


def shared_temp() -> Path | None:
    """The computer's ``/tmp``, or None where there is none."""
    if sys.platform == "win32":
        return None
    path = Path("/tmp").resolve()
    return path if path.is_dir() else None


def _long_default() -> Path | None:
    """The folder macOS gives each account, such as ``/var/folders/v_/<30 characters>/T``."""
    if sys.platform != "darwin":
        return None
    try:
        return Path(os.confstr(_DARWIN_USER_TEMP_DIR) or "").resolve()
    except (OSError, ValueError):
        return None


def _parent() -> Path:
    usual, shared = Path(tempfile.gettempdir()).resolve(), shared_temp()
    if shared is None or not (usual.is_relative_to(shared) or usual == _long_default()):
        return usual
    other = Path("/var/tmp").resolve()
    if other.is_dir() and os.access(other, os.W_OK | os.X_OK) and not other.is_relative_to(shared):
        return other
    return usual


def _is_private(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    if not stat.S_ISDIR(info.st_mode):
        return False
    return not hasattr(os, "getuid") or (info.st_uid == os.getuid() and not info.st_mode & 0o077)


def _make_private(path: Path) -> bool:
    try:
        path.mkdir(mode=0o700)
    except FileExistsError:
        pass
    except OSError:
        return False
    return _is_private(path)


def temp_base() -> Path:
    """This account's folder. Another account may hold the usual name in a shared place."""
    parent = _parent()
    usual = parent / (f"wright-{os.getuid()}" if hasattr(os, "getuid") else "wright")
    if _make_private(usual):
        return usual
    with _lock:
        fallback = _fallbacks.get(parent)
        if fallback is None or not _is_private(fallback):
            fallback = _fallbacks[parent] = Path(tempfile.mkdtemp(prefix="wright-", dir=parent)).resolve()
        return fallback


def private_directory(prefix: str) -> Path:
    """A new directory for Wright's own files."""
    parent = temp_base() / "run"
    for folder in (parent, parent := parent / str(os.getpid())):
        if not _make_private(folder):
            raise OSError(f"{folder} is not a private directory")
    return Path(tempfile.mkdtemp(prefix=prefix, dir=parent))


def _folder_name(session_id: str) -> str:
    if session_id and all(char.isascii() and (char.isalnum() or char in "-_") for char in session_id):
        return session_id
    return hashlib.sha256(session_id.encode()).hexdigest()[:16]


def session_temp(session_id: str) -> Path:
    """The session's temporary folder, created when missing. It lasts across commands and restarts."""
    parent = temp_base() / "sessions"
    path = parent / _folder_name(session_id)
    if not _make_private(parent) or not _make_private(path):
        raise OSError(f"{path} is not a private directory")
    _use_own_group(path)
    return path


def _use_own_group(path: Path) -> None:
    """On macOS files take the group of their folder, which below ``/var/tmp`` is wheel.

    Programs and tests expect a file they create to belong to the person's own group.
    """
    if sys.platform == "win32":
        return
    try:
        if path.stat().st_gid != os.getgid():
            os.chown(path, -1, os.getgid())
    except OSError:
        pass  # The folder works all the same.


def delete_session_temp(session_id: str) -> None:
    remove_tree(temp_base() / "sessions" / _folder_name(session_id))


def prune_session_temps(*, keep: str = "") -> None:
    """Remove folders of sessions that nobody used for a week, and what a killed Wright left behind.

    That includes the text of its commands, which may hold secrets.
    """
    kept = _folder_name(keep)
    _prune("sessions", _UNUSED_SECONDS, lambda name: name == kept)
    _prune("run", _LEFT_BEHIND_SECONDS, _runs)


def _runs(process: str) -> bool:
    if not process.isdigit() or sys.platform == "win32":  # there, asking with a signal would end it
        return False
    try:
        os.kill(int(process), 0)
    except ProcessLookupError:
        return False
    except (OSError, OverflowError):
        return True
    return True


def _prune(name: str, seconds: int, needed: Callable[[str], bool]) -> None:
    limit = time.time() - seconds
    try:
        entries = list((temp_base() / name).iterdir())
    except OSError:
        return
    for path in entries:
        try:
            unused = path.lstat().st_mtime < limit and not needed(path.name)
        except OSError:
            continue
        if unused:
            remove_tree(path)


__all__ = ["delete_session_temp", "private_directory", "prune_session_temps", "session_temp", "shared_temp", "temp_base"]
