"""Which Wright processes go on without a terminal.

Each one holds a lock for as long as it lives and describes itself in a record beside it.
A record whose lock is free was left by a process that crashed or was killed, with the
sessions it was working on.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
import threading
import time
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from .file_lock import FileLock, FileLockUnavailable
from .open_files import once_free
from .paths import wright_home


def background_dir() -> Path:
    """Beside the sockets, where commands of the agent can neither read nor write."""
    return wright_home() / "run" / "background"


@dataclass(frozen=True)
class HostRecord:
    pid: int
    # ``console`` serves the web page for every project; ``session`` is a terminal or a single task that went on.
    kind: str
    project_root: str
    version: str = ""
    # Started to stay, rather than left over from a terminal.
    resident: bool = False
    # The address of the web page, with the token that signs in.
    url: str = field(default="", repr=False)
    started_at: str = ""
    # The sessions with unfinished work: ``project_root`` and ``session_id``.
    working: tuple[dict[str, str], ...] = ()

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> HostRecord:
        return cls(
            pid=int(value["pid"]), kind=str(value["kind"]), project_root=str(value.get("project_root") or ""),
            version=str(value.get("version") or ""), resident=bool(value.get("resident")),
            url=str(value.get("url") or ""), started_at=str(value.get("started_at") or ""),
            working=tuple(
                {"project_root": str(item["project_root"]), "session_id": str(item["session_id"])}
                for item in value.get("working") or ()
            ),
        )


class BackgroundHost:
    """This process in the list, until ``close`` or its end."""

    def __init__(self, kind: str, project_root: Path, *, version: str = "", resident: bool = False, url: str = "") -> None:
        folder = background_dir()
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        name = uuid4().hex
        self._path = folder / f"{name}.json"
        self._lock = FileLock(folder / f"{name}.lock", blocking=False).acquire()
        self._guard = threading.Lock()
        self.record = HostRecord(
            pid=os.getpid(), kind=kind, project_root=str(project_root), version=version, resident=resident, url=url,
            started_at=datetime.now(timezone.utc).isoformat(),
        )
        self._write()

    def set_working(self, sessions: Iterable[dict[str, str]]) -> None:
        working = tuple(sessions)
        with self._guard:
            if self._lock is None or working == self.record.working:
                return
            self.record = HostRecord(**{**asdict(self.record), "working": working})
            self._write()

    def _write(self) -> None:
        descriptor, name = tempfile.mkstemp(prefix=".", dir=self._path.parent)  # 0600
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(asdict(self.record), stream)
            once_free(lambda: os.replace(name, self._path))
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(name)
            raise

    def close(self) -> None:
        with self._guard:
            lock, self._lock = self._lock, None
            if lock is None:
                return
            _discard(self._path, lock)

    def __enter__(self) -> BackgroundHost:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def _discard(path: Path, lock: FileLock) -> None:
    """Remove a record and its lock file. The name is never used again, so nobody can be left with an older lock."""
    with contextlib.suppress(OSError):
        path.unlink(missing_ok=True)
    lock.release()
    with contextlib.suppress(OSError):
        lock.path.unlink(missing_ok=True)


def _read(path: Path) -> HostRecord | None:
    try:
        return HostRecord.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _records() -> list[Path]:
    try:
        return sorted(path for path in background_dir().glob("*.json") if not path.name.startswith("."))
    except OSError:
        return []


def _held(path: Path) -> FileLock | None:
    """The lock of a record whose process is gone, or None while it lives."""
    lock = FileLock(path.with_suffix(".lock"), blocking=False)
    try:
        return lock.acquire()
    except FileLockUnavailable:
        return None


def live_hosts() -> list[HostRecord]:
    """The processes that run right now, oldest first."""
    found = []
    for path in _records():
        lock = _held(path)
        if lock is None:
            if (record := _read(path)) is not None:
                found.append(record)
        else:
            lock.release()
    return sorted(found, key=lambda record: record.started_at)


def take_interrupted(max_age: float) -> list[dict[str, str]]:
    """The sessions that processes were working on when they were cut off. Each is handed out once."""
    sessions: list[dict[str, str]] = []
    for path in _records():
        lock = _held(path)
        if lock is None:
            continue
        with contextlib.suppress(OSError):
            record = _read(path)
            if record is not None and time.time() - path.stat().st_mtime <= max_age:
                sessions += [item for item in record.working if item not in sessions]
        _discard(path, lock)
    return sessions


__all__ = ["BackgroundHost", "HostRecord", "background_dir", "live_hosts", "take_interrupted"]
