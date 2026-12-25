import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows bootstrap only")

if sys.platform == "win32":
    from wright.infrastructure.runtime import windows_sandbox as sandbox


def test_failed_setup_preserves_child_cleanup_journal(tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox, "runtime_dir", lambda: tmp_path)
    monkeypatch.setattr(sandbox.native, "current_sid", lambda: "owner")
    monkeypatch.setattr(sandbox.native, "private_directory", lambda *args: None)
    sandbox._write_state({"accounts": {"offline": "old"}})

    def fail_setup(argv, **kwargs):
        state = sandbox._read()
        state.update(state="failed", error="ACL denied", account_sids={"offline": "test-sid"})
        sandbox._write_state(state)
        return subprocess.CompletedProcess(argv, 1)

    monkeypatch.setattr(subprocess, "run", fail_setup)
    with pytest.raises(sandbox.SandboxUnavailable, match="ACL denied"):
        sandbox.initialize(cleanup=True, elevated=True)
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


def test_mxc_without_setup_refuses_launch(tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox, "runtime_dir", lambda: tmp_path)
    assert sandbox.status()["provider"] == "Microsoft MXC"
    assert not sandbox.status()["available"]
    with pytest.raises(sandbox.SandboxUnavailable, match="MXC"):
        sandbox.launch("echo hello", None, tmp_path, tmp_path / "cwd")
    assert not list(tmp_path.iterdir())


def test_mxc_drained_output_releases_scratch_and_keeps_cwd(tmp_path):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    (scratch / "output.log").write_bytes(b"finished")
    (scratch / "cwd").write_text(str(tmp_path), encoding="utf-8")
    process = subprocess.Popen([sys.executable, "-c", "pass"], stdin=subprocess.PIPE)
    handle = sandbox.WindowsProcessHandle(process, scratch, scratch / "cwd")
    assert handle.wait(timeout=10) == 0
    assert handle.read_output(20) == b"finished"
    assert handle.read_output(20) is None
    assert not scratch.exists()
    assert handle.cwd_result().value == str(tmp_path)
    assert handle.terminate()


@pytest.mark.parametrize("x64", [False, True])
def test_legacy_powershell_only_on_native_x64(tmp_path, monkeypatch, x64):
    tools = {name: tmp_path / name for name in ("node.exe", "powershell.exe")}
    monkeypatch.setattr(sandbox, "_find_tool", tools.get)
    monkeypatch.setattr(sandbox, "_native_x64", lambda: x64)
    if x64:
        assert sandbox._tools()[1] == tools["powershell.exe"]
    else:
        with pytest.raises(sandbox.SandboxUnavailable, match="PowerShell 7"):
            sandbox._tools()
    tools["pwsh.exe"] = tmp_path / "pwsh.exe"
    assert sandbox._tools()[1] == tools["pwsh.exe"]


def test_the_sandbox_starts_windows_tools_before_ones_found_on_the_path(monkeypatch, tmp_path):
    from wright.infrastructure.runtime import windows_sandbox

    (tmp_path / "whoami.exe").write_bytes(b"")
    monkeypatch.setenv("PATH", str(tmp_path))
    first, *rest = windows_sandbox._broker_environment()["PATH"].split(os.pathsep)
    assert (Path(first) / "whoami.exe").is_file() and first != str(tmp_path)
    assert str(tmp_path) in rest
