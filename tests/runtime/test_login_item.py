"""The files that have the system start Wright at login."""

from __future__ import annotations

import plistlib
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from wright.infrastructure.runtime import login_item
from wright.infrastructure.runtime.login_item import LoginItem

COMMAND = ["/opt/my tools/wright", "background", "run"]


def test_launchd_starts_it_through_the_persons_shell(tmp_path):
    item = LoginItem(tmp_path, "darwin")
    assert not item.enabled
    item.enable(COMMAND, "/bin/zsh", {"WRIGHT_HOME": "/data/w"})
    written = plistlib.loads(item.path.read_bytes())
    assert written["ProgramArguments"] == ["/bin/zsh", "-ilc", "exec '/opt/my tools/wright' background run"]
    assert written["RunAtLoad"] and written["KeepAlive"] == {"SuccessfulExit": False}
    assert written["EnvironmentVariables"] == {"WRIGHT_HOME": "/data/w"} and item.enabled
    if shutil.which("plutil"):
        subprocess.run(["plutil", "-lint", str(item.path)], check=True, capture_output=True)
    item.disable()
    item.disable()
    assert not item.enabled and not item.path.exists()


@pytest.mark.parametrize("shell", ["", "/usr/bin/nu"])
def test_systemd_unit_is_enabled_by_its_link(tmp_path, shell, monkeypatch):
    monkeypatch.delenv("SHELL", raising=False)
    item = LoginItem(tmp_path, "linux")
    item.enable(COMMAND, shell, {"WRIGHT_HOME": "/data/100%"})
    text = item.path.read_text()
    assert """ExecStart="/bin/sh" "-lc" "exec '/opt/my tools/wright' background run\"""" in text
    assert 'Environment="WRIGHT_HOME=/data/100%%"' in text and "Restart=on-failure" in text
    link = item.path.parent / "default.target.wants" / item.path.name
    assert link.resolve() == item.path.resolve() and item.enabled
    item.enable(COMMAND)  # again, as after an update
    item.disable()
    assert not link.is_symlink() and not item.enabled


def test_other_systems_have_none(tmp_path):
    assert not LoginItem(tmp_path, "win32").supported


def test_a_server_starts_it_without_a_login(tmp_path, monkeypatch):
    ran = []
    monkeypatch.setattr(login_item.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(login_item.subprocess, "run", lambda command, **_: ran.append(command) or SimpleNamespace(returncode=0))
    item = LoginItem(tmp_path, "linux")
    assert item.set_boot_start(True) and item.run_now()
    assert ran[0] == ["/bin/loginctl", "--no-ask-password", "enable-linger"]
    assert ran[-1] == ["/bin/systemctl", "--user", "restart", "wright-background.service"]
    monkeypatch.setattr(login_item.shutil, "which", lambda _name: None)
    assert not item.set_boot_start(True) and not item.run_now()
    assert not LoginItem(tmp_path, "darwin").set_boot_start(True)
