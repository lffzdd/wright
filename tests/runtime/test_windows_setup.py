import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows bootstrap only")

if sys.platform == "win32":
    import msvcrt

    from wright.infrastructure.runtime import windows_sandbox as sandbox


def test_failed_setup_preserves_child_cleanup_journal(tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox, "runtime_dir", lambda: tmp_path)
    monkeypatch.setattr(sandbox.native, "current_sid", lambda: "owner")
    monkeypatch.setattr(sandbox.native, "private_directory", lambda *args: None)
    monkeypatch.setattr(sandbox.native, "protect", lambda *args, **kwargs: b"test")
    monkeypatch.setattr(sandbox, "_safe_runtime_roots", list)

    def fail_setup(argv, **kwargs):
        state = sandbox._read()
        state.update(state="failed", error="ACL denied", account_sids={"offline": "test-sid"})
        sandbox._write_state(state)
        return subprocess.CompletedProcess(argv, 1)

    monkeypatch.setattr(subprocess, "run", fail_setup)
    with pytest.raises(sandbox.SandboxUnavailable, match="ACL denied"):
        sandbox.initialize(elevated=True)
    assert sandbox._read()["account_sids"] == {"offline": "test-sid"}


def test_cleanup_does_not_rewrite_unchanged_acl(tmp_path, monkeypatch):
    # Setup journals before applying an ACL, so a failed grant can be absent.
    writes = []
    monkeypatch.setattr(sandbox.native, "set_acl", lambda *args: writes.append(args) or 5)
    sandbox.native.acl(str(tmp_path), "S-1-5-21-123456-234567-345678-1001", 0, remove=True)
    assert not writes


@pytest.mark.parametrize("deny", [False, True])
def test_cleanup_removes_owned_entry(tmp_path, monkeypatch, deny):
    identity = "S-1-5-21-123456-234567-345678-1001"
    sandbox.native.acl(str(tmp_path), identity, 0x1200A9, deny=deny)
    writes = []
    original = sandbox.native.set_acl

    def record_write(*args):
        writes.append(args[0])
        return original(*args)

    monkeypatch.setattr(sandbox.native, "set_acl", record_write)
    sandbox.native.acl(str(tmp_path), identity, 0, remove=True)
    assert writes == [str(tmp_path)]
    sandbox.native.acl(str(tmp_path), identity, 0, remove=True)
    assert writes == [str(tmp_path)]


def test_runtime_roots_exclude_os_managed_directories():
    roots = [Path(path) for path in sandbox._safe_runtime_roots()]
    for key in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)"):
        if key in os.environ:
            assert not any(root.is_relative_to(Path(os.environ[key]).resolve()) for root in roots)


def test_appcontainer_can_write_only_granted_directory(tmp_path):
    native = sandbox.native
    name = "Wright.Test." + uuid4().hex
    sid = native.package_sid(name)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    native.acl(str(workspace), sid, 0x1301BF)
    with native.package_profile(name, sid), open(os.devnull, "r+b") as stream:
        handle = msvcrt.get_osfhandle(stream.fileno())
        os.set_handle_inheritable(handle, True)
        cmd = r'cmd.exe /d /c "echo yes > inside.txt & echo no > ..\outside.txt"'
        process = native.appcontainer_process(cmd, str(workspace), dict(os.environ), sid, [], handle, handle)
        try:
            assert native.wait(process.process, 10000) == 0
        finally:
            native.close(process.thread)
            native.close(process.process)
    assert (workspace / "inside.txt").is_file()
    assert not (tmp_path / "outside.txt").exists()
