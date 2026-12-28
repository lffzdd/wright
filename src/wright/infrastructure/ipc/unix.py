"""Unix sockets that only the current user can reach.

The directory is private (0700) and both ends check that the other runs as the
same user, so a socket planted by someone else is refused as well.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import socket
import stat
import struct
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import uuid4

from ...core.logger import get_logger
from ...core.paths import wright_home
from ...domain.gateway.session_links import Channel, ChannelListener, LinkError
from .frames import MAX_FRAME_BYTES, decode, encode

logger = get_logger(__name__)

_LENGTH = struct.Struct(">I")
# sun_path holds 104 bytes on macOS and 108 on Linux, the closing NUL included.
_MAX_PATH_BYTES = 103
_NEW_SOCKET_SECONDS = 60
# A peer that stops reading must not hold a sender for ever.
_SEND_SECONDS = 30.0


def socket_directory() -> Path:
    """A private directory short enough for a socket path."""
    preferred = wright_home() / "run"
    if len(os.fsencode(preferred / f"{uuid4().hex}.sock")) <= _MAX_PATH_BYTES:
        return private_directory(preferred)
    # A long home directory: a short, private place per home instead. It is in a
    # shared directory, hence the checks in private_directory. Not /tmp: sandboxed
    # commands may write there and could put their own socket in place of ours.
    return private_directory(short_directory(wright_home()))


def short_directory(home: Path) -> Path:
    name = hashlib.sha256(os.fsencode(home)).hexdigest()[:12]
    return Path("/var/tmp") / f"wright-{os.getuid()}-{name}"


def _remove_socket(path: Path) -> None:
    with contextlib.suppress(OSError):
        path.unlink()
    if path.parent == short_directory(wright_home()):
        with contextlib.suppress(OSError):  # others still have sockets in it
            path.parent.rmdir()


def _remove_left_behind(directory: Path) -> None:
    """Remove the sockets of processes that were killed: nobody listens there any more."""
    for path in directory.glob("*.sock"):
        with contextlib.suppress(OSError):
            # One that was just made refuses connections too, until its process listens.
            if not stat.S_ISSOCK(path.lstat().st_mode) or time.time() - path.lstat().st_mtime < _NEW_SOCKET_SECONDS:
                continue
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                probe.settimeout(0.2)
                try:
                    probe.connect(str(path))
                except ConnectionRefusedError:
                    _remove_socket(path)


def private_directory(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(FileExistsError):
        path.mkdir(mode=0o700)
    found = path.lstat()
    if not stat.S_ISDIR(found.st_mode) or found.st_uid != os.getuid():
        raise LinkError(f"{path} is not a directory of this user; remove it and try again")
    if stat.S_IMODE(found.st_mode) & 0o077:
        path.chmod(0o700)
    return path


def peer_uid(connection: socket.socket) -> int:
    """The user the other end runs as, from the kernel."""
    if sys.platform == "linux":
        credentials = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        return struct.unpack("3i", credentials)[1]
    if sys.platform == "darwin":
        # struct xucred from <sys/ucred.h>, read with getsockopt(SOL_LOCAL, LOCAL_PEERCRED).
        version, uid = struct.unpack_from("II", connection.getsockopt(0, 1, 76))
        if version != 0:
            raise LinkError("this system reports peer credentials in an unknown form")
        return uid
    raise LinkError("this system cannot tell which user is on the other end")


def _require_same_user(connection: socket.socket) -> None:
    if peer_uid(connection) != os.getuid():
        raise LinkError("the other end runs as a different user")


class UnixChannel(Channel):
    def __init__(self, connection: socket.socket) -> None:
        self._socket = connection
        self._sending = threading.Lock()
        self._closed = False
        connection.settimeout(None)
        with contextlib.suppress(OSError):
            seconds = int(_SEND_SECONDS)
            connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, struct.pack("ll", seconds, 0))

    def send(self, message: dict[str, Any]) -> None:
        data = encode(message)
        try:
            with self._sending:
                self._socket.sendall(_LENGTH.pack(len(data)) + data)
        except OSError as exc:
            self.close()  # part of a frame may be out; nothing after it could be read
            raise LinkError("the connection to the other Wright process ended") from exc

    def receive(self, timeout: float | None = None) -> dict[str, Any]:
        try:
            if timeout is not None:
                self._socket.settimeout(timeout)
            length = _LENGTH.unpack(self._read(_LENGTH.size))[0]
            if length > MAX_FRAME_BYTES:
                raise LinkError("the other Wright process sent an oversized message")
            return decode(self._read(length))
        except OSError as exc:
            raise LinkError("the connection to the other Wright process ended") from exc
        finally:
            if timeout is not None and not self._closed:
                with contextlib.suppress(OSError):
                    self._socket.settimeout(None)

    def _read(self, count: int) -> bytes:
        parts = bytearray()
        while len(parts) < count:
            part = self._socket.recv(min(count - len(parts), 1 << 20))
            if not part:
                raise LinkError("the connection to the other Wright process ended")
            parts += part
        return bytes(parts)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        with contextlib.suppress(OSError):
            self._socket.shutdown(socket.SHUT_RDWR)
        self._socket.close()


class UnixListener(ChannelListener):
    def __init__(self) -> None:
        self._closed = False
        self._socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self._path = self._bind()
            self.address = str(self._path)
            self._path.chmod(0o600)
            self._socket.listen(16)
            _remove_left_behind(self._path.parent)
            # Closing a socket does not wake accept() everywhere, so it looks up now and then.
            self._socket.settimeout(0.5)
        except OSError:
            self._socket.close()
            raise

    def _bind(self) -> Path:
        for attempt in range(5):
            path = socket_directory() / f"{uuid4().hex}.sock"
            try:
                self._socket.bind(str(path))
                return path
            except FileNotFoundError:  # the last one to leave just removed the short directory
                if attempt == 4:
                    raise
        raise AssertionError("unreachable")

    def serve(self, on_channel: Callable[[Channel], None]) -> None:
        while not self._closed:
            try:
                connection, _address = self._socket.accept()
            except TimeoutError:
                continue
            except OSError:
                if not self._closed:
                    logger.warning("could not accept a connection", exc_info=True)
                    time.sleep(0.5)  # out of file descriptors, say; it may pass
                continue
            try:
                _require_same_user(connection)
            except (LinkError, OSError) as exc:
                logger.warning("refused a connection: %s", exc)
                connection.close()
                continue
            on_channel(UnixChannel(connection))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._socket.close()
        _remove_socket(self._path)


def connect(address: str, *, timeout: float) -> Channel:
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        connection.settimeout(timeout)
        connection.connect(address)
        _require_same_user(connection)
    except OSError as exc:
        connection.close()
        raise LinkError(f"cannot reach the other Wright process: {exc}") from exc
    except LinkError:
        connection.close()
        raise
    return UnixChannel(connection)


def discard(address: str) -> None:
    """Remove the socket a crashed process left behind."""
    path = Path(address)
    if path.suffix == ".sock" and path.parent in (wright_home() / "run", short_directory(wright_home())):
        _remove_socket(path)


__all__ = [
    "UnixChannel", "UnixListener", "connect", "discard", "peer_uid", "private_directory", "short_directory",
    "socket_directory",
]
