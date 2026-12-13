"""Small Win32 binding shared with the trusted Windows command runner.

This file deliberately has no Wright or third-party imports. The runner is
copied to protected runtime storage and executed with the base interpreter.
"""

from __future__ import annotations

import ctypes as c
from contextlib import contextmanager
from ctypes import wintypes as w

kernel = c.WinDLL("kernel32", use_last_error=True)
security = c.WinDLL("advapi32", use_last_error=True)


class SID_ATTRIBUTES(c.Structure):
    _fields_ = [("Sid", c.c_void_p), ("Attributes", w.DWORD)]


class TRUSTEE(c.Structure):
    _fields_ = [("MultipleTrustee", c.c_void_p), ("Operation", c.c_int), ("Form", c.c_int), ("Type", c.c_int), ("Name", c.c_void_p)]


class ACCESS(c.Structure):
    _fields_ = [("Permissions", w.DWORD), ("Mode", c.c_int), ("Inheritance", w.DWORD), ("Trustee", TRUSTEE)]


class STARTUP(c.Structure):
    _fields_ = [("cb", w.DWORD), ("reserved", w.LPWSTR), ("desktop", w.LPWSTR), ("title", w.LPWSTR),
               ("x", w.DWORD), ("y", w.DWORD), ("xsize", w.DWORD), ("ysize", w.DWORD),
               ("xchars", w.DWORD), ("ychars", w.DWORD), ("fill", w.DWORD), ("flags", w.DWORD),
               ("show", w.WORD), ("reserved_size", w.WORD), ("reserved_data", c.c_void_p),
               ("stdin", w.HANDLE), ("stdout", w.HANDLE), ("stderr", w.HANDLE)]


class PROCESS(c.Structure):
    _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


class JOB_LIMIT(c.Structure):
    _fields_ = [("process_time", c.c_int64), ("job_time", c.c_int64), ("flags", w.DWORD),
               ("min_working", c.c_size_t), ("max_working", c.c_size_t), ("active_limit", w.DWORD),
               ("affinity", c.c_size_t), ("priority", w.DWORD), ("scheduling", w.DWORD)]


class JOB_EXTENDED(c.Structure):
    _fields_ = [("basic", JOB_LIMIT), ("io", c.c_uint64 * 6), ("process_memory", c.c_size_t),
               ("job_memory", c.c_size_t), ("peak_process", c.c_size_t), ("peak_job", c.c_size_t)]


class JOB_ACCOUNTING(c.Structure):
    _fields_ = [("times", c.c_int64 * 4), ("faults", w.DWORD), ("total", w.DWORD), ("active", w.DWORD), ("terminated", w.DWORD)]


def bind(dll, name, args, result=w.BOOL):
    function = getattr(dll, name)
    function.argtypes = args
    function.restype = result
    return function


close = bind(kernel, "CloseHandle", [w.HANDLE])
resume = bind(kernel, "ResumeThread", [w.HANDLE], w.DWORD)
wait = bind(kernel, "WaitForSingleObject", [w.HANDLE, w.DWORD], w.DWORD)
local_free = bind(kernel, "LocalFree", [c.c_void_p], c.c_void_p)
exit_code = bind(kernel, "GetExitCodeProcess", [w.HANDLE, c.POINTER(w.DWORD)])
convert_sid = bind(security, "ConvertStringSidToSidW", [w.LPCWSTR, c.POINTER(c.c_void_p)])
get_acl = bind(security, "GetNamedSecurityInfoW", [w.LPWSTR, c.c_int, w.DWORD, c.c_void_p, c.c_void_p,
                                                            c.POINTER(c.c_void_p), c.c_void_p, c.POINTER(c.c_void_p)], w.DWORD)
set_acl = bind(security, "SetNamedSecurityInfoW", [w.LPWSTR, c.c_int, w.DWORD, c.c_void_p, c.c_void_p, c.c_void_p, c.c_void_p], w.DWORD)
merge_acl = bind(security, "SetEntriesInAclW", [w.ULONG, c.POINTER(ACCESS), c.c_void_p, c.POINTER(c.c_void_p)], w.DWORD)


def check(value, message="Windows sandbox operation failed"):
    if not value:
        raise c.WinError(c.get_last_error(), message)
    return value


def _remove_explicit_entries(dacl, sid):
    """REVOKE_ACCESS leaves deny ACEs behind. Edit only this SID in the local copy."""
    if not dacl:
        return False
    size_info = (w.DWORD * 3)()
    info = bind(security, "GetAclInformation", [c.c_void_p, c.c_void_p, w.DWORD, c.c_int])
    check(info(dacl, size_info, c.sizeof(size_info), 2))  # AclSizeInformation
    get_ace = bind(security, "GetAce", [c.c_void_p, w.DWORD, c.POINTER(c.c_void_p)])
    equal = bind(security, "EqualSid", [c.c_void_p, c.c_void_p])
    delete = bind(security, "DeleteAce", [c.c_void_p, w.DWORD])
    changed = False
    for index in reversed(range(size_info[0])):
        ace = c.c_void_p()
        check(get_ace(dacl, index, c.byref(ace)))
        kind, flags = c.string_at(ace, 2)
        # ACCESS_ALLOWED_ACE and ACCESS_DENIED_ACE have a header and mask before SidStart.
        if kind in (0, 1) and not flags & 0x10 and equal(ace.value + 8, sid):
            check(delete(dacl, index))
            changed = True
    return changed


def acl(path: str, identity: str, mask: int, *, deny=False, remove=False, registry=False):
    """Change only this capability's ACE; never restore a stale whole DACL."""
    sid = c.c_void_p()
    check(convert_sid(identity, c.byref(sid)))
    descriptor = c.c_void_p()
    old = c.c_void_p()
    new = c.c_void_p()
    object_type = 4 if registry else 1
    try:
        error = get_acl(path, object_type, 4, None, None, c.byref(old), None, c.byref(descriptor))
        if error:
            raise c.WinError(error)
        if remove:
            # The setup journal is written before the grant, which may have failed.
            if not _remove_explicit_entries(old, sid):
                return
            updated = old
        else:
            entry = ACCESS(mask, 3 if deny else 1, 3 if not registry else 2,
                           TRUSTEE(None, 0, 0, 1, sid))
            error = merge_acl(1, c.byref(entry), old, c.byref(new))
            if error:
                raise c.WinError(error)
            updated = new
        error = set_acl(path, object_type, 4, None, None, updated, None)
        if error:
            raise c.WinError(error)
    finally:
        for pointer in (sid, descriptor, new):
            if pointer:
                local_free(pointer)


def new_job():
    create = bind(kernel, "CreateJobObjectW", [c.c_void_p, w.LPCWSTR], w.HANDLE)
    handle = check(create(None, None))
    limits = JOB_EXTENDED()
    limits.basic.flags = 0x2000  # KILL_ON_JOB_CLOSE; children cannot break away.
    set_info = bind(kernel, "SetInformationJobObject", [w.HANDLE, c.c_int, c.c_void_p, w.DWORD])
    check(set_info(handle, 9, c.byref(limits), c.sizeof(limits)))
    return handle


def job_active(handle) -> bool:
    query = bind(kernel, "QueryInformationJobObject", [w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.c_void_p])
    info = JOB_ACCOUNTING()
    check(query(handle, 1, c.byref(info), c.sizeof(info), None))
    return bool(info.active)


def assign_job(job, process):
    assign = bind(kernel, "AssignProcessToJobObject", [w.HANDLE, w.HANDLE])
    check(assign(job, process))


def terminate_job(job):
    terminate = bind(kernel, "TerminateJobObject", [w.HANDLE, w.UINT])
    check(terminate(job, 1))


def logon_process(username, password, executable, commandline, cwd):
    start = STARTUP()
    start.cb = c.sizeof(start)
    process = PROCESS()
    create = bind(security, "CreateProcessWithLogonW", [w.LPCWSTR, w.LPCWSTR, w.LPCWSTR, w.DWORD, w.LPCWSTR,
                 w.LPWSTR, w.DWORD, c.c_void_p, w.LPCWSTR, c.POINTER(STARTUP), c.POINTER(PROCESS)])
    check(create(username, ".", password, 1, executable, c.create_unicode_buffer(commandline),
                 0x08000004, None, cwd, c.byref(start), c.byref(process)))
    return process


def package_sid(name: str) -> str:
    api = c.WinDLL("userenv", use_last_error=True)
    derive = bind(api, "DeriveAppContainerSidFromAppContainerName", [w.LPCWSTR, c.POINTER(c.c_void_p)], c.c_long)
    sid = c.c_void_p()
    result = derive(name, c.byref(sid))
    if result:
        raise c.WinError(result)
    output = w.LPWSTR()
    convert = bind(security, "ConvertSidToStringSidW", [c.c_void_p, c.POINTER(w.LPWSTR)])
    try:
        check(convert(sid, c.byref(output)))
        return output.value
    finally:
        if output:
            local_free(output)
        bind(security, "FreeSid", [c.c_void_p], c.c_void_p)(sid)


@contextmanager
def package_profile(name, expected_sid):
    api = c.WinDLL("userenv", use_last_error=True)
    create = bind(api, "CreateAppContainerProfile", [w.LPCWSTR, w.LPCWSTR, w.LPCWSTR, c.c_void_p,
                                                     w.DWORD, c.POINTER(c.c_void_p)], c.c_long)
    delete = bind(api, "DeleteAppContainerProfile", [w.LPCWSTR], c.c_long)
    if package_sid(name) != expected_sid:
        raise ValueError("AppContainer identity mismatch")
    sid = c.c_void_p()
    result = create(name, name, name, None, 0, c.byref(sid))
    if result:
        raise c.WinError(result)
    bind(security, "FreeSid", [c.c_void_p], c.c_void_p)(sid)
    try:
        yield
    finally:
        result = delete(name)
        if result:
            raise c.WinError(result)


def appcontainer_process(commandline, cwd, environment, package, capabilities, output_handle, input_handle):
    class EXTENDED(c.Structure):
        _fields_ = [("startup", STARTUP), ("attributes", c.c_void_p)]

    class CAPABILITIES(c.Structure):
        _fields_ = [("package", c.c_void_p), ("sids", c.POINTER(SID_ATTRIBUTES)),
                    ("count", w.DWORD), ("reserved", w.DWORD)]

    init = bind(kernel, "InitializeProcThreadAttributeList", [c.c_void_p, w.DWORD, w.DWORD, c.POINTER(c.c_size_t)])
    update = bind(kernel, "UpdateProcThreadAttribute", [c.c_void_p, w.DWORD, c.c_size_t, c.c_void_p,
                                                        c.c_size_t, c.c_void_p, c.c_void_p])
    delete = bind(kernel, "DeleteProcThreadAttributeList", [c.c_void_p], None)
    size = c.c_size_t()
    init(None, 1, 0, c.byref(size))
    storage = c.create_string_buffer(size.value)
    check(init(storage, 1, 0, c.byref(size)))
    pointers = []
    try:
        for identity in [package, *capabilities]:
            sid = c.c_void_p()
            check(convert_sid(identity, c.byref(sid)))
            pointers.append(sid)
        entries = (SID_ATTRIBUTES * len(capabilities))(*(SID_ATTRIBUTES(p, 4) for p in pointers[1:]))
        caps = CAPABILITIES(pointers[0], entries if capabilities else None, len(entries), 0)
        check(update(storage, 0, 0x20009, c.byref(caps), c.sizeof(caps), None, None))
        start = EXTENDED()
        start.attributes = c.addressof(storage)
        start.startup.cb = c.sizeof(start)
        start.startup.flags = 0x100
        start.startup.stdin = input_handle
        start.startup.stdout = output_handle
        start.startup.stderr = output_handle
        process = PROCESS()
        create = bind(kernel, "CreateProcessW", [w.LPCWSTR, w.LPWSTR, c.c_void_p, c.c_void_p, w.BOOL,
                      w.DWORD, c.c_void_p, w.LPCWSTR, c.POINTER(EXTENDED), c.POINTER(PROCESS)])
        block = c.create_unicode_buffer("\0".join(f"{key}={value}" for key, value in sorted(environment.items())) + "\0\0")
        check(create(None, c.create_unicode_buffer(commandline), None, None, True,
                     0x08080400, block, cwd, c.byref(start), c.byref(process)), "AppContainer launch failed")
        return process
    finally:
        delete(storage)
        for pointer in pointers:
            local_free(pointer)


class BLOB(c.Structure):
    _fields_ = [("size", w.DWORD), ("data", c.POINTER(c.c_ubyte))]


def protect(data: bytes, decrypt=False, machine=False) -> bytes:
    crypt = c.WinDLL("crypt32", use_last_error=True)
    source_data = (c.c_ubyte * len(data)).from_buffer_copy(data)
    source = BLOB(len(data), source_data)
    target = BLOB()
    function = bind(crypt, "CryptUnprotectData" if decrypt else "CryptProtectData",
                    [c.POINTER(BLOB), c.c_void_p, c.c_void_p, c.c_void_p, c.c_void_p, w.DWORD, c.POINTER(BLOB)])
    check(function(c.byref(source), None, None, None, None, 5 if machine and not decrypt else 1, c.byref(target)))
    try:
        return c.string_at(target.data, target.size)
    finally:
        local_free(target.data)


def current_sid() -> str:
    token = w.HANDLE()
    current = bind(kernel, "GetCurrentProcess", [], w.HANDLE)
    open_token = bind(security, "OpenProcessToken", [w.HANDLE, w.DWORD, c.POINTER(w.HANDLE)])
    check(open_token(current(), 8, c.byref(token)))
    try:
        size = w.DWORD()
        query = bind(security, "GetTokenInformation", [w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.POINTER(w.DWORD)])
        query(token, 1, None, 0, c.byref(size))
        data = c.create_string_buffer(size.value)
        check(query(token, 1, data, size, c.byref(size)))
        sid = c.cast(data, c.POINTER(SID_ATTRIBUTES)).contents.Sid
        output = w.LPWSTR()
        convert = bind(security, "ConvertSidToStringSidW", [c.c_void_p, c.POINTER(w.LPWSTR)])
        check(convert(sid, c.byref(output)))
        try:
            return output.value
        finally:
            local_free(output)
    finally:
        close(token)


def private_directory(path: str, owner: str):
    descriptor = c.c_void_p()
    convert = bind(security, "ConvertStringSecurityDescriptorToSecurityDescriptorW", [w.LPCWSTR, w.DWORD, c.POINTER(c.c_void_p), c.c_void_p])
    check(convert(f"D:P(A;OICI;FA;;;{owner})(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)", 1, c.byref(descriptor), None))
    try:
        present, defaulted, dacl = w.BOOL(), w.BOOL(), c.c_void_p()
        get_dacl = bind(security, "GetSecurityDescriptorDacl", [c.c_void_p, c.POINTER(w.BOOL), c.POINTER(c.c_void_p), c.POINTER(w.BOOL)])
        check(get_dacl(descriptor, c.byref(present), c.byref(dacl), c.byref(defaulted)))
        error = set_acl(path, 1, 4 | 0x80000000, None, None, dacl, None)
        if error:
            raise c.WinError(error)
    finally:
        local_free(descriptor)


def process_identity(pid):
    open_process = bind(kernel, "OpenProcess", [w.DWORD, w.BOOL, w.DWORD], w.HANDLE)
    handle = open_process(0x1000, False, pid)
    if not handle:
        return None
    try:
        creation, exited, system, user = (w.FILETIME() for _ in range(4))
        get_times = bind(kernel, "GetProcessTimes", [w.HANDLE, c.POINTER(w.FILETIME), c.POINTER(w.FILETIME), c.POINTER(w.FILETIME), c.POINTER(w.FILETIME)])
        if not get_times(handle, c.byref(creation), c.byref(exited), c.byref(system), c.byref(user)):
            return None
        return creation.dwHighDateTime << 32 | creation.dwLowDateTime
    finally:
        close(handle)
