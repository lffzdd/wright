"""Elevated cleanup only for accounts and ACLs created before the MXC migration."""

import ctypes as c
import json
import os
import sys
from pathlib import Path

import windows_native as native
import windows_wfp as wfp


def account_sid(name):
    # Resolve the SID without printing credentials or depending on localized groups.
    lookup = native.bind(native.security, "LookupAccountNameW", [native.w.LPCWSTR, native.w.LPCWSTR, c.c_void_p,
                         c.POINTER(native.w.DWORD), native.w.LPWSTR, c.POINTER(native.w.DWORD), c.POINTER(native.w.DWORD)])
    sid_size, domain_size, use = native.w.DWORD(), native.w.DWORD(), native.w.DWORD()
    lookup(None, name, None, c.byref(sid_size), None, c.byref(domain_size), c.byref(use))
    sid, domain = c.create_string_buffer(sid_size.value), c.create_unicode_buffer(domain_size.value)
    native.check(lookup(None, name, sid, c.byref(sid_size), domain, c.byref(domain_size), c.byref(use)))
    output = native.w.LPWSTR()
    convert = native.bind(native.security, "ConvertSidToStringSidW", [c.c_void_p, c.POINTER(native.w.LPWSTR)])
    native.check(convert(sid, c.byref(output)))
    try:
        return output.value
    finally:
        native.local_free(output)


def save(path, state):
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as file:
        json.dump(state, file, indent=2)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temporary, path)


def main(root: Path, action: str):
    config_path = root / "state.json"
    state = json.loads(config_path.read_text(encoding="utf-8"))
    state.update(bootstrap_pid=os.getpid(), bootstrap_started=native.process_identity(os.getpid()))
    save(config_path, state)
    if action != "cleanup":
        raise ValueError("Only legacy cleanup is supported")
    if state.get("network"):
        wfp.remove(state["network"])
        state.pop("network")
        save(config_path, state)
    for entry in list(state.get("acl_journal", [])):
        if entry.get("registry") or Path(entry["path"]).exists():
            native.acl(entry["path"], entry["sid"], 0, remove=True, registry=entry.get("registry", False))
        state["acl_journal"].remove(entry)
        save(config_path, state)
    net = c.WinDLL("netapi32")
    delete = native.bind(net, "NetUserDel", [native.w.LPCWSTR, native.w.LPCWSTR], native.w.DWORD)
    for kind, sid in list(state.get("account_sids", {}).items()):
        name = state["accounts"][kind]
        try:
            current = account_sid(name)
        except OSError as error:
            if error.winerror != 1332:
                raise
            current = None  # A prior cleanup may have deleted it before journaling.
        if current is not None:
            if current != sid:
                raise RuntimeError("Sandbox account identity changed; refusing to delete another account")
            error = delete(None, name)
            if error not in (0, 2221):
                raise c.WinError(error)
        del state["account_sids"][kind]
        save(config_path, state)
    state.pop("accounts", None)
    state["state"] = "setup_required"
    (root / "credentials.bin").unlink(missing_ok=True)
    state.pop("error", None)
    save(config_path, state)


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve()
    try:
        main(root, sys.argv[2])
    except Exception as error:
        path = root / "state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state.update(state="failed", error=f"{type(error).__name__}: {error}")
        save(path, state)
        raise
