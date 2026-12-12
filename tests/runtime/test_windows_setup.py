"""Exercise the setup journal without creating accounts or changing ACLs."""

import importlib.util
import runpy
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from wright.infrastructure import runtime
from wright.infrastructure.runtime.sandbox_profile import SandboxUnavailable


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    native = Mock()
    native.current_sid.return_value = "owner"
    native.protect.return_value = b"protected"
    for name, binding in (("windows_native", native), ("windows_wfp", Mock()), ("windows_process", Mock())):
        monkeypatch.setattr(runtime, name, binding, raising=False)
        monkeypatch.setitem(sys.modules, f"{runtime.__name__}.{name}", binding)
    spec = importlib.util.find_spec(f"{runtime.__name__}.windows_sandbox")
    sandbox = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sandbox)
    monkeypatch.setattr(sandbox, "runtime_dir", lambda: tmp_path)
    monkeypatch.setattr(sys, "getwindowsversion", lambda: SimpleNamespace(build=22631), raising=False)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    return sandbox


def test_runtime_acls_only_target_tool_installations(sandbox, tmp_path, monkeypatch):
    windows = tmp_path / "Windows"
    programs = tmp_path / "Program Files"
    git = programs / "Git" / "cmd"
    python = tmp_path / "Python"
    for directory in (windows, git, python):
        directory.mkdir(parents=True)
    monkeypatch.setenv("SystemRoot", str(windows))
    monkeypatch.setenv("ProgramFiles", str(programs))
    monkeypatch.setattr(sys, "_base_executable", str(python / "python.exe"), raising=False)
    monkeypatch.setattr(sys, "base_prefix", str(python))
    monkeypatch.setattr(sandbox.shutil, "which", lambda name: str(git / "git.exe") if name == "git" else None)
    assert sandbox._safe_runtime_roots() == [str(python.resolve()), str(git.parent.resolve())]


def test_failed_windows_setup_keeps_child_cleanup_journal(sandbox, monkeypatch):
    monkeypatch.setattr(sandbox, "_safe_runtime_roots", list)

    def failed_setup(argv, **kwargs):
        state = sandbox._read()
        state.update(state="failed", error="Access is denied", account_sids={"offline": "worker"},
                     acl_journal=[{"path": "runtime", "sid": "worker"}])
        sandbox._write_state(state)
        return subprocess.CompletedProcess(argv, 1)

    monkeypatch.setattr(subprocess, "run", failed_setup)
    with pytest.raises(SandboxUnavailable, match="Access is denied"):
        sandbox.initialize(elevated=True)
    assert not sandbox.status()["available"]
    state = sandbox._read()
    assert state["account_sids"] == {"offline": "worker"}
    assert state["acl_journal"] == [{"path": "runtime", "sid": "worker"}]


def test_worker_modules_are_separate_from_private_setup_files(sandbox, tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox, "_safe_runtime_roots", list)
    monkeypatch.setattr(subprocess, "run", lambda argv, **kwargs: subprocess.CompletedProcess(argv, 1))
    with pytest.raises(SandboxUnavailable):
        sandbox.initialize(elevated=True)
    assert (tmp_path / "credentials.bin").is_file()
    assert {file.name for file in (tmp_path / "runner").iterdir()} == {"windows_runner.py", "windows_native.py"}


def test_previous_setup_without_worker_modules_requires_reinitialization(sandbox, tmp_path):
    (tmp_path / "credentials.bin").write_bytes(b"protected")
    sandbox._write_state({"state": "ready", "network": {}, "account_sids": {"offline": "worker"}})
    status = sandbox.status()
    assert not status["available"]
    assert status["state"] == "setup_required"


def test_policy_access_is_limited_to_existing_powershell_keys(monkeypatch):
    registry = MagicMock()
    registry.OpenKey.side_effect = [MagicMock(), FileNotFoundError(), FileNotFoundError(), MagicMock()]
    monkeypatch.setitem(sys.modules, "winreg", registry)
    monkeypatch.setitem(sys.modules, "windows_native", SimpleNamespace(w=wintypes))
    monkeypatch.setitem(sys.modules, "windows_wfp", Mock())
    setup = runpy.run_path(str(Path(runtime.__file__).with_name("windows_setup.py")))
    assert list(setup["powershell_policy_keys"]()) == [
        r"MACHINE\Software\Policies\Microsoft\PowerShellCore",
        r"USERS\.DEFAULT\Software\Policies\Microsoft\Windows\PowerShell",
    ]
    registry.CreateKey.assert_not_called()
