"""Session ownership as lock files beside the checkpoints of a project.

``live/<session>.lock`` is held for as long as the session is open and
``live/<session>.json`` says how to reach the owner. Only the lock counts: a
record whose lock is free was left by a process that crashed.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import tempfile
from pathlib import Path

from ...core.file_lock import FileLock, FileLockUnavailable
from ...core.open_files import once_free
from ...core.paths import live_session_dir
from ...domain.gateway.session_links import (
    Channel,
    ChannelListener,
    LinkError,
    SessionClaim,
    SessionLinks,
    SessionOwnedError,
    SessionOwner,
)

if sys.platform == "win32":
    from . import windows as transport

    _Listener = transport.PipeListener
else:
    from . import unix as transport

    _Listener = transport.UnixListener


class FileSessionLinks(SessionLinks):
    def __init__(self, project_root: Path) -> None:
        self.directory = live_session_dir(project_root)

    def _path(self, session_id: str, suffix: str) -> Path:
        if not session_id or Path(session_id).name != session_id or "\\" in session_id or session_id in {".", ".."}:
            raise LinkError("invalid session id")
        return self.directory / f"{session_id}{suffix}"

    def _lock(self, session_id: str) -> FileLock:
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        return FileLock(self._path(session_id, ".lock"), blocking=False)

    def claim(self, session_id: str) -> SessionClaim:
        lock = self._lock(session_id)
        try:
            lock.acquire()
        except FileLockUnavailable as exc:
            raise SessionOwnedError(session_id) from exc
        self._forget(session_id)
        return _FileClaim(session_id, lock, self)

    def _forget(self, session_id: str) -> None:
        """Remove the record of an owner that is gone. The caller holds the lock."""
        stale = self._read(session_id)
        if stale is not None and stale.pid != os.getpid():
            transport.discard(stale.address)
        self._remove_record(session_id)

    def _remove_record(self, session_id: str) -> None:
        # One that cannot be removed does no harm: only the lock counts, and the next owner replaces it.
        with contextlib.suppress(OSError):
            once_free(lambda: self._path(session_id, ".json").unlink(missing_ok=True))

    def _read(self, session_id: str) -> SessionOwner | None:
        try:
            value = json.loads(self._path(session_id, ".json").read_text(encoding="utf-8"))
            return SessionOwner.from_dict(value)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def write(self, owner: SessionOwner) -> None:
        target = self._path(owner.session_id, ".json")
        descriptor, name = tempfile.mkstemp(prefix=f".{owner.session_id}.", dir=self.directory)  # 0600
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(owner.to_dict(), stream)
            once_free(lambda: os.replace(name, target))
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(name)
            raise

    def owner(self, session_id: str) -> SessionOwner | None:
        # Without a record there is no reason to touch the lock, which another process may be about to take.
        found = self._read(session_id)
        if found is None:
            return None
        lock = self._lock(session_id)
        try:
            lock.acquire()
        except FileLockUnavailable:
            return self._read(session_id)
        try:
            self._forget(session_id)
        finally:
            lock.release()
        return None

    def owners(self) -> list[SessionOwner]:
        try:
            names = sorted(path.stem for path in self.directory.glob("*.json") if not path.name.startswith("."))
        except OSError:
            return []
        return [owner for name in names if (owner := self.owner(name)) is not None]

    def listen(self) -> ChannelListener:
        try:
            return _Listener()
        except OSError as exc:
            raise LinkError(f"cannot listen for other Wright processes: {exc}") from exc

    def connect(self, owner: SessionOwner, *, timeout: float) -> Channel:
        return transport.connect(owner.address, timeout=timeout)


class _FileClaim(SessionClaim):
    def __init__(self, session_id: str, lock: FileLock, links: FileSessionLinks) -> None:
        self.session_id = session_id
        self._lock = lock
        self._links = links

    def publish(self, owner: SessionOwner) -> None:
        self._links.write(owner)

    def release(self) -> None:
        if self._lock is None:
            return
        lock, self._lock = self._lock, None
        self._links._remove_record(self.session_id)
        lock.release()


__all__ = ["FileSessionLinks"]
