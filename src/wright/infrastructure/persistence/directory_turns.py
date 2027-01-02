"""The queue of each execution directory as a small file every process reads.

A ticket names the process that took it. Each process holds a lock of its own
for as long as it lives, so tickets of a process that is gone are recognized
by that lock being free, and dropped.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from ...core.file_lock import FileLock, FileLockUnavailable
from ...core.paths import directory_turns_dir
from ...domain.gateway.directory_turns import (
    DirectoryTicket,
    DirectoryTurns,
    DirectoryUser,
)

_SETTLED_SECONDS = 60.0

_guard = threading.Lock()
_alive: dict[Path, _Alive] = {}


class _Alive:
    """This process's sign of life, held until it exits."""

    def __init__(self, directory: Path) -> None:
        self.pid = os.getpid()
        self.token = f"{self.pid}-{uuid4().hex}"
        directory.mkdir(parents=True, exist_ok=True)
        _remove_signs_of_the_dead(directory)
        self._lock = FileLock(directory / f"{self.token}.alive", blocking=False).acquire()


def _remove_signs_of_the_dead(directory: Path) -> None:
    for path in directory.glob("*.alive"):
        with contextlib.suppress(OSError):
            # A new one is locked right after it is created; leave it the time for that.
            if time.time() - path.stat().st_mtime > _SETTLED_SECONDS:
                _is_dead(path)


def _is_dead(sign: Path) -> bool:
    """Whether the process of this file is gone. The file is then removed."""
    lock = FileLock(sign, blocking=False)
    try:
        lock.acquire()
    except FileLockUnavailable:
        return False
    lock.release()
    # The name is never used again, so removing the file cannot split its lock.
    with contextlib.suppress(OSError):
        sign.unlink()
    return True


def _sign_of_life(directory: Path) -> _Alive:
    with _guard:
        found = _alive.get(directory)
        if found is None or found.pid != os.getpid():
            found = _alive[directory] = _Alive(directory)
        return found


class FileDirectoryTurns(DirectoryTurns):
    def __init__(self, directory: Path | None = None) -> None:
        self._directory = directory

    @property
    def directory(self) -> Path:
        return self._directory or directory_turns_dir()

    def _path(self, root: str) -> Path:
        return self.directory / f"{hashlib.sha256(root.encode('utf-8', 'surrogatepass')).hexdigest()[:24]}.json"

    def enter(self, execution_root: str, label: str) -> DirectoryTicket:
        me = _sign_of_life(self.directory)
        ticket = {"id": uuid4().hex, "process": me.token, "pid": me.pid, "label": label}
        with self._queue(execution_root) as queue:
            queue.append(ticket)
        return _FileTicket(self, execution_root, ticket)

    def used_elsewhere(self, execution_root: str) -> DirectoryUser | None:
        path = self._path(execution_root)
        if not path.is_file() and not path.with_suffix(".active").is_file():
            return None
        me = _sign_of_life(self.directory)
        with self._queue(execution_root) as queue:
            return next((_user(item) for item in queue if item["process"] != me.token), None)

    def ahead(self, root: str, ticket: dict[str, Any], active: FileLock) -> DirectoryUser | None:
        with self._queue(root) as queue:
            if ticket not in queue:  # the file was removed by hand; join again at the end
                queue.append(ticket)
            if queue[0] != ticket:
                return _user(queue[0])
            # Hold through execution. A missing or damaged queue may only be
            # rebuilt when no process has already begun its turn.
            active.acquire()
            return None

    def leave(self, root: str, ticket_id: str) -> None:
        with self._queue(root) as queue:
            queue[:] = [item for item in queue if item["id"] != ticket_id]

    @contextlib.contextmanager
    def _queue(self, root: str) -> Any:
        """The queue without the tickets of dead processes; saved when it changed."""
        path = self._path(root)
        self.directory.mkdir(parents=True, exist_ok=True)
        with FileLock(path.with_suffix(".lock")):
            stored = self._read(path)
            dead = {token for token in {item["process"] for item in stored} if not self._lives(token)}
            queue = [item for item in stored if item["process"] not in dead]
            yield queue
            if queue != stored:
                self._write(path, root, queue)

    def _lives(self, token: str) -> bool:
        if token == _sign_of_life(self.directory).token:
            return True
        return not _is_dead(self.directory / f"{token}.alive")

    @staticmethod
    def _read(path: Path) -> list[dict[str, Any]]:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            value = None
        items = value.get("queue") if isinstance(value, dict) else None
        if isinstance(items, list) and all(
            isinstance(item, dict) and all(isinstance(item.get(key), str) for key in ("id", "process", "label"))
            and item["process"] and all(char.isalnum() or char == "-" for char in item["process"])
            for item in items
        ):
            return items
        # This check runs under the queue lock, as does admission. Other I/O
        # errors propagate: a temporary read failure must never erase the queue.
        with FileLock(path.with_suffix(".active"), blocking=False):
            return []

    def _write(self, path: Path, root: str, queue: list[dict[str, Any]]) -> None:
        descriptor, name = tempfile.mkstemp(prefix=".turns-", dir=self.directory)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump({"directory": root, "queue": queue}, stream)
            os.replace(name, path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(name)
            raise


def _user(item: dict[str, Any]) -> DirectoryUser:
    return DirectoryUser(label=item["label"], pid=int(item.get("pid") or 0))


class _FileTicket(DirectoryTicket):
    def __init__(self, turns: FileDirectoryTurns, root: str, ticket: dict[str, Any]) -> None:
        self._turns = turns
        self._root = root
        self._ticket = ticket
        self._active = FileLock(turns._path(root).with_suffix(".active"), blocking=False)
        self._left = False

    def blocked_by(self) -> DirectoryUser | None:
        return self._turns.ahead(self._root, self._ticket, self._active)

    def leave(self) -> None:
        if not self._left:
            self._left = True
            self._active.release()
            self._turns.leave(self._root, self._ticket["id"])


__all__ = ["FileDirectoryTurns"]
