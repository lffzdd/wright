"""Owning everything a Windows process starts, and knowing when all of it has ended.

Import this on Windows only.
"""

from __future__ import annotations

import ctypes as c
import time
from collections.abc import Awaitable, Callable

import wright.infrastructure.runtime.windows_native as native

# Popen has no name for CREATE_SUSPENDED.
CREATE_FLAGS = 0x08000000 | 0x00000004  # CREATE_NO_WINDOW | CREATE_SUSPENDED

_ACCESS = 0x0001 | 0x0100 | 0x0800  # TERMINATE, SET_QUOTA, SUSPEND_RESUME
_SYNCHRONIZE = 0x00100000
_TIMEOUT = 0x102
_MORE_DATA = 234
_MAX_MEMBERS = 1024

_open = native.bind(native.kernel, "OpenProcess", [native.w.DWORD, native.w.BOOL, native.w.DWORD], native.w.HANDLE)
_query = native.bind(
    native.kernel, "QueryInformationJobObject",
    [native.w.HANDLE, c.c_int, c.c_void_p, native.w.DWORD, c.c_void_p],
)
_terminate = native.bind(native.kernel, "TerminateProcess", [native.w.HANDLE, native.w.UINT])
# Popen closes the thread handle that ResumeThread needs.
_resume = native.bind(c.WinDLL("ntdll"), "NtResumeProcess", [native.w.HANDLE], c.c_long)


class _Members(c.Structure):
    _fields_ = [("assigned", native.w.DWORD), ("listed", native.w.DWORD), ("pids", c.c_size_t * _MAX_MEMBERS)]


class ProcessJob:
    """A Job Object around a process that was created with ``CREATE_FLAGS``.

    The process is let go only once it is in the job. A launcher, such as a
    venv's python.exe or npx, may start the real program within a millisecond;
    one that was put in the job while running could have left that outside.
    """

    def __init__(self, pid: int) -> None:
        process = native.check(_open(_ACCESS, False, pid), "the new process cannot be opened")
        self._job = None
        try:
            self._job = native.new_job()
            native.assign_job(self._job, process)
            if _resume(process) < 0:
                raise OSError("the new process cannot be started")
        except BaseException:
            _terminate(process, 1)
            self._close()
            raise
        finally:
            native.close(process)

    def members(self) -> list[int]:
        found = _Members()
        if not _query(self._job, 3, c.byref(found), c.sizeof(found), None) and c.get_last_error() != _MORE_DATA:
            raise c.WinError(c.get_last_error())
        return list(found.pids[:found.listed])

    async def end(self, seconds: float, sleep: Callable[[float], Awaitable[None]]) -> bool:
        """End every process and wait until they are gone, which ending does not. False if some are not in time.

        The job stops counting a process a little before it has really ended, so
        this waits for the processes themselves.
        """
        handles: list[int] = []
        try:
            handles += [handle for pid in self.members() if (handle := _open(_SYNCHRONIZE, False, pid))]
            native.terminate_job(self._job)
            deadline = time.monotonic() + seconds
            while native.job_active(self._job) or any(native.wait(handle, 0) == _TIMEOUT for handle in handles):
                if time.monotonic() >= deadline:
                    return False
                await sleep(0.02)
            return True
        finally:
            for handle in handles:
                native.close(handle)
            self._close()

    def _close(self) -> None:
        if self._job:
            native.close(self._job)
            self._job = None
