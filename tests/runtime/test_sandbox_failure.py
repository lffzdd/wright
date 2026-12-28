"""Isolation startup failures cannot run an ordinary fallback process."""
from dataclasses import replace

import pytest

from wright.domain.policy.permission.types import InvocationGrant, InvocationIdentity
from wright.infrastructure.runtime.local import LocalExecutionBackend
from wright.infrastructure.runtime.sandbox import SandboxUnavailable


def test_unavailable_sandbox_never_executes_the_command(tmp_path, monkeypatch):
    import wright.infrastructure.runtime.sandbox as sandbox
    backend = LocalExecutionBackend(tmp_path, lambda: tmp_path)
    cwd = backend.cwd()
    grant = InvocationGrant(InvocationIdentity("test"), "local", cwd, frozenset({"shell"}), shell_readable=(cwd,), shell_writable=(cwd,))
    def unavailable(*_, **__):
        raise SandboxUnavailable("Isolation unavailable")
    monkeypatch.setattr(sandbox, "launch", unavailable)
    command = "echo escaped > fallback.txt"
    with pytest.raises(SandboxUnavailable):
        backend.start_shell(command, cwd=cwd, grant=replace(grant, command=command, subject=command))
    assert not (tmp_path / "fallback.txt").exists()


def test_ubuntus_restriction_is_explained_and_looked_at_anew(tmp_path, monkeypatch):
    from wright.infrastructure.runtime import sandbox

    restricted = tmp_path / "restricted"
    restricted.write_text("1\n")
    answers = [(False, "bwrap: loopback: Failed RTM_NEWADDR"), (True, "")]
    monkeypatch.setattr(sandbox, "_USERNS_RESTRICTED", restricted)
    monkeypatch.setattr(sandbox, "_provider", lambda: "/usr/bin/bwrap")
    monkeypatch.setattr(sandbox.sys, "platform", "linux")

    def probe(_provider):
        return answers.pop(0)

    probe.cache_clear = lambda: None
    monkeypatch.setattr(sandbox, "_probe", probe)
    refused = sandbox.sandbox_status()
    assert not refused["available"] and "/etc/apparmor.d/bwrap" in refused["detail"]
    assert "profile bwrap /usr/bin/bwrap flags=(unconfined)" in refused["detail"]
    assert sandbox.sandbox_status()["available"]
    restricted.write_text("0\n")
    assert sandbox._blocked_by_apparmor("/usr/bin/bwrap") == ""
