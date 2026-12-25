"""Named pipes that only the current user can open.

The pipe's access list names the current user alone, remote clients are
refused by the system, and both ends check the user of the other process. The
system calls are in ``PipeSystem`` so that the rules around them can be tested
on any platform.
"""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable
from typing import Any
from uuid import uuid4

from ...core.logger import get_logger
from ...domain.gateway.session_links import Channel, ChannelListener, LinkError
from .frames import MAX_FRAME_BYTES, decode, encode

logger = get_logger(__name__)

PIPE_PREFIX = "\\\\.\\pipe\\wright-"
_PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
_SECURITY_SQOS_PRESENT = 0x00100000
_SECURITY_IDENTIFICATION = 0x00010000
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_TOKEN_QUERY = 0x0008
_BUFFER_BYTES = 65536
_POLL_SECONDS = 0.5


def pipe_security(sid: str) -> str:
    """Full access for one user and nobody else: no Everyone, network or other accounts."""
    return f"D:P(A;;GA;;;{sid})"


class PipeSystem:
    """The Windows calls behind a pipe. Only created on Windows."""

    def __init__(self) -> None:
        import _winapi
        import ctypes
        from ctypes import wintypes

        self._win: Any = _winapi
        self._c: Any = ctypes
        self._w: Any = wintypes
        self._kernel: Any = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        self._security: Any = ctypes.WinDLL("advapi32", use_last_error=True)  # type: ignore[attr-defined]
        self._sid = ""

    def _call(self, library: Any, name: str, arguments: list[Any], result: Any = None) -> Any:
        function = getattr(library, name)
        function.argtypes = arguments
        function.restype = self._w.BOOL if result is None else result
        return function

    def _check(self, value: Any) -> Any:
        if not value:
            raise self._c.WinError(self._c.get_last_error())
        return value

    # Users

    def current_sid(self) -> str:
        if not self._sid:
            process = self._call(self._kernel, "GetCurrentProcess", [], self._w.HANDLE)()
            self._sid = self._token_sid(process)
        return self._sid

    def process_sid(self, pid: int) -> str:
        open_process = self._call(
            self._kernel, "OpenProcess", [self._w.DWORD, self._w.BOOL, self._w.DWORD], self._w.HANDLE,
        )
        handle = self._check(open_process(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid))
        try:
            return self._token_sid(handle)
        finally:
            self._win.CloseHandle(handle)

    def _token_sid(self, process: Any) -> str:
        c, w = self._c, self._w

        class SidAndAttributes(c.Structure):
            _fields_ = [("Sid", c.c_void_p), ("Attributes", w.DWORD)]  # noqa: RUF012

        token = w.HANDLE()
        open_token = self._call(self._security, "OpenProcessToken", [w.HANDLE, w.DWORD, c.POINTER(w.HANDLE)])
        self._check(open_token(process, _TOKEN_QUERY, c.byref(token)))
        try:
            query = self._call(
                self._security, "GetTokenInformation",
                [w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.POINTER(w.DWORD)],
            )
            size = w.DWORD()
            query(token, 1, None, 0, c.byref(size))  # TokenUser; the first call only reports the size
            data = c.create_string_buffer(size.value)
            self._check(query(token, 1, data, size, c.byref(size)))
            text = w.LPWSTR()
            convert = self._call(self._security, "ConvertSidToStringSidW", [c.c_void_p, c.POINTER(w.LPWSTR)])
            self._check(convert(c.cast(data, c.POINTER(SidAndAttributes)).contents.Sid, c.byref(text)))
            try:
                return str(text.value)
            finally:
                self._free(text)
        finally:
            self._win.CloseHandle(token.value)

    def _free(self, pointer: Any) -> None:
        self._call(self._kernel, "LocalFree", [self._c.c_void_p], self._c.c_void_p)(pointer)

    # Pipes

    def create(self, address: str, *, first: bool, sddl: str) -> int:
        """A waiting instance of the pipe, open to the users in ``sddl`` only."""
        c, w, win = self._c, self._w, self._win

        class SecurityAttributes(c.Structure):
            _fields_ = [("length", w.DWORD), ("descriptor", c.c_void_p), ("inherit", w.BOOL)]  # noqa: RUF012

        descriptor = c.c_void_p()
        convert = self._call(
            self._security, "ConvertStringSecurityDescriptorToSecurityDescriptorW",
            [w.LPCWSTR, w.DWORD, c.POINTER(c.c_void_p), c.c_void_p],
        )
        self._check(convert(sddl, 1, c.byref(descriptor), None))
        try:
            attributes = SecurityAttributes(c.sizeof(SecurityAttributes), descriptor, False)
            flags = win.PIPE_ACCESS_DUPLEX | win.FILE_FLAG_OVERLAPPED
            if first:  # fails if someone else already serves this name
                flags |= win.FILE_FLAG_FIRST_PIPE_INSTANCE
            return win.CreateNamedPipe(
                address, flags,
                win.PIPE_TYPE_MESSAGE | win.PIPE_READMODE_MESSAGE | win.PIPE_WAIT | _PIPE_REJECT_REMOTE_CLIENTS,
                win.PIPE_UNLIMITED_INSTANCES, _BUFFER_BYTES, _BUFFER_BYTES, 0, c.addressof(attributes),
            )
        finally:
            self._free(descriptor)

    def wait_for_client(self, handle: int, stopping: Callable[[], bool]) -> bool:
        """Whether a client connected before ``stopping``."""
        win = self._win
        try:
            pending = win.ConnectNamedPipe(handle, overlapped=True)
        except OSError as exc:
            if exc.winerror == win.ERROR_NO_DATA:  # type: ignore[attr-defined]
                return True  # it came and went already; reading will say so
            raise
        while win.WaitForMultipleObjects([pending.event], False, int(_POLL_SECONDS * 1000)) == win.WAIT_TIMEOUT:
            if stopping():
                pending.cancel()
                return False
        pending.GetOverlappedResult(True)
        return True

    def open(self, address: str, timeout: float) -> int:
        win = self._win
        win.WaitNamedPipe(address, max(1, int(timeout * 1000)))
        handle = win.CreateFile(
            address, win.GENERIC_READ | win.GENERIC_WRITE, 0, win.NULL, win.OPEN_EXISTING,
            # The server may learn who connects but not act in their name.
            win.FILE_FLAG_OVERLAPPED | _SECURITY_SQOS_PRESENT | _SECURITY_IDENTIFICATION, win.NULL,
        )
        win.SetNamedPipeHandleState(handle, win.PIPE_READMODE_MESSAGE, None, None)
        return handle

    def peer_pid(self, handle: int, *, server: bool) -> int:
        """The process at the other end; ``server`` says that this end is the server."""
        name = "GetNamedPipeClientProcessId" if server else "GetNamedPipeServerProcessId"
        pid = self._w.ULONG()
        self._check(self._call(self._kernel, name, [self._w.HANDLE, self._c.POINTER(self._w.ULONG)])(
            handle, self._c.byref(pid),
        ))
        return int(pid.value)

    def stream(self, handle: int) -> Any:
        from multiprocessing.connection import (
            PipeConnection,  # type: ignore[attr-defined]
        )

        return PipeConnection(handle)

    def close(self, handle: int) -> None:
        self._win.CloseHandle(handle)


def _require_same_user(system: PipeSystem, handle: int, *, server: bool) -> None:
    if system.process_sid(system.peer_pid(handle, server=server)) != system.current_sid():
        raise LinkError("the other end runs as a different user")


class PipeChannel(Channel):
    def __init__(self, stream: Any) -> None:
        self._stream = stream
        self._sending = threading.Lock()
        self._closed = threading.Event()

    def send(self, message: dict[str, Any]) -> None:
        data = encode(message)
        try:
            with self._sending:
                self._stream.send_bytes(data)
        except (OSError, EOFError, ValueError) as exc:
            self.close()
            raise LinkError("the connection to the other Wright process ended") from exc

    def receive(self, timeout: float | None = None) -> dict[str, Any]:
        waited = 0.0
        try:
            # A blocked read would keep the handle busy while another thread closes it.
            while not self._stream.poll(_POLL_SECONDS):
                waited += _POLL_SECONDS
                if self._closed.is_set() or (timeout is not None and waited >= timeout):
                    raise LinkError("the connection to the other Wright process ended")
            return decode(self._stream.recv_bytes(MAX_FRAME_BYTES))
        except (OSError, EOFError, TypeError) as exc:
            raise LinkError("the connection to the other Wright process ended") from exc

    def close(self) -> None:
        if self._closed.is_set():
            return
        self._closed.set()
        with contextlib.suppress(OSError):
            self._stream.close()


class PipeListener(ChannelListener):
    def __init__(self, system: PipeSystem | None = None) -> None:
        self._system = system or PipeSystem()
        self.address = f"{PIPE_PREFIX}{uuid4().hex}"
        self._closed = threading.Event()
        self._sddl = pipe_security(self._system.current_sid())
        self._waiting = self._system.create(self.address, first=True, sddl=self._sddl)

    def serve(self, on_channel: Callable[[Channel], None]) -> None:
        while not self._closed.is_set():
            handle = self._waiting
            if not self._system.wait_for_client(handle, self._closed.is_set):
                self._system.close(handle)
                return
            if self._closed.is_set():  # it came while we were closing
                self._system.close(handle)
                return
            # Before this client is served, so that the name never goes unserved.
            self._waiting = self._system.create(self.address, first=False, sddl=self._sddl)
            try:
                _require_same_user(self._system, handle, server=True)
            except (LinkError, OSError) as exc:
                logger.warning("refused a connection: %s", exc)
                self._system.close(handle)
                continue
            on_channel(PipeChannel(self._system.stream(handle)))
        self._system.close(self._waiting)

    def close(self) -> None:
        self._closed.set()


def connect(address: str, *, timeout: float, system: PipeSystem | None = None) -> Channel:
    if not address.startswith(PIPE_PREFIX):
        raise LinkError("not the address of a Wright process on this computer")
    system = system or PipeSystem()
    try:
        handle = system.open(address, timeout)
    except OSError as exc:
        raise LinkError(f"cannot reach the other Wright process: {exc}") from exc
    try:
        _require_same_user(system, handle, server=False)
    except (LinkError, OSError) as exc:
        system.close(handle)
        raise LinkError(f"cannot trust the other end: {exc}") from exc
    return PipeChannel(system.stream(handle))


def discard(address: str) -> None:
    """Pipes end with their process; there is nothing to remove."""


__all__ = ["PIPE_PREFIX", "PipeChannel", "PipeListener", "PipeSystem", "connect", "discard", "pipe_security"]
