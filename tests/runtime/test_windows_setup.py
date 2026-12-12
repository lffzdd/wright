"""Exercise the setup journal without creating accounts or changing ACLs."""

import importlib.util
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from wright.infrastructure import runtime
from wright.infrastructure.runtime.sandbox_profile import SandboxUnavailable


def test_failed_windows_setup_keeps_child_cleanup_journal(tmp_path, monkeypatch):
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
    monkeypatch.setattr(sandbox, "_safe_runtime_roots", list)
    monkeypatch.setattr(sys, "getwindowsversion", lambda: SimpleNamespace(build=22631), raising=False)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0, raising=False)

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
