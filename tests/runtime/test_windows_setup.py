import subprocess
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows bootstrap only")

if sys.platform == "win32":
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
