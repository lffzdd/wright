"""Remove only the network filters journaled by a legacy Windows setup."""

import ctypes as c
from ctypes import wintypes as w
from uuid import UUID

import windows_native as native


class GUID(c.Structure):
    _fields_ = [("first", c.c_uint32), ("second", c.c_uint16), ("third", c.c_uint16), ("tail", c.c_ubyte * 8)]

    @classmethod
    def parse(cls, value):
        return cls.from_buffer_copy(UUID(str(value)).bytes_le)


api = c.WinDLL("fwpuclnt", use_last_error=True)


def check(error):
    if error:
        raise OSError(error, "Windows Filtering Platform operation failed")


def engine():
    handle = w.HANDLE()
    function = native.bind(api, "FwpmEngineOpen0", [w.LPCWSTR, w.DWORD, c.c_void_p, c.c_void_p, c.POINTER(w.HANDLE)], w.DWORD)
    check(function(None, 10, None, None, c.byref(handle)))
    return handle


def close(handle):
    check(native.bind(api, "FwpmEngineClose0", [w.HANDLE], w.DWORD)(handle))


def check_removal(error):
    # Idempotent recovery of a journaled transaction that never committed.
    if error not in (0, 0x80320003, 0x80320007):
        check(error)


def remove(state: dict) -> None:
    handle = engine()
    delete = native.bind(api, "FwpmFilterDeleteByKey0", [w.HANDLE, c.POINTER(GUID)], w.DWORD)
    try:
        for key in state.get("filters", []):
            check_removal(delete(handle, c.byref(GUID.parse(key))))
        sub = native.bind(api, "FwpmSubLayerDeleteByKey0", [w.HANDLE, c.POINTER(GUID)], w.DWORD)
        if state.get("sublayer"):
            check_removal(sub(handle, c.byref(GUID.parse(state["sublayer"]))))
    finally:
        close(handle)
