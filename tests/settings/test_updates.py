from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest

from wright import __version__
from wright.application.settings.releases import Release
from wright.application.settings.updates import UpdateError, Updates
from wright.common.errors import coded
from wright.domain.gateway.installer import InstallError
from wright.infrastructure.runtime import installation
from wright.infrastructure.runtime.installation import Installation

NEW = Release("99.0.0", "https://x/99", "Notes", "https://x/99.whl")


class Installer:
    def __init__(self, broken=False):
        self.installed, self.broken, self.app = [], broken, False

    def in_app(self):
        return self.app

    def requirement(self):
        return "https://x/old.whl"

    def install(self, requirement):
        self.installed.append(requirement)
        if self.broken and len(self.installed) == 1:
            raise coded(InstallError("does not start"), "error.update_broken")
        return "99.0.0"


def test_an_update_remembers_the_way_back(tmp_path):
    installer = Installer()
    updates = Updates(tmp_path / "updates.json", installer, release=lambda version: NEW)
    with pytest.raises(UpdateError):
        updates.back()
    assert updates.update() == "99.0.0"
    assert updates.previous() == __version__
    updates.back()
    assert installer.installed == [NEW.wheel, "https://x/old.whl"]


def test_the_copy_in_the_desktop_app_is_left_to_the_app(tmp_path):
    installer = Installer()
    updates = Updates(tmp_path / "updates.json", installer, release=lambda version: NEW)
    updates.update()
    installer.app = True
    assert updates.check()["in_app"] and updates.previous() == ""

    (tmp_path / "python").mkdir()
    (tmp_path / "runtime.json").write_text("{}")
    bundled = Installation(tmp_path / "python")
    assert bundled.in_app() and bundled.requirement() == ""
    with pytest.raises(InstallError) as refused:
        bundled.install("https://x/99.whl")
    assert refused.value.display_code == "error.update_app"
    assert not Installation(tmp_path).in_app()


def test_a_new_version_that_does_not_start_is_taken_back(tmp_path):
    installer = Installer(broken=True)
    updates = Updates(tmp_path / "updates.json", installer, release=lambda version: NEW)
    with pytest.raises(InstallError):
        updates.update()
    assert installer.installed == [NEW.wheel, "https://x/old.whl"]
    assert updates.previous() == ""


def test_nothing_is_installed_without_a_newer_release(tmp_path):
    installer = Installer()
    same = Release(__version__, "https://x", "", "https://x/same.whl")
    assert Updates(tmp_path / "u.json", installer, release=lambda version: same).update() == ""
    for release in (None, Release("99.0.0", "https://x")):
        with pytest.raises(UpdateError):
            Updates(tmp_path / "u.json", installer, release=lambda version, found=release: found).update()
    with pytest.raises(UpdateError):
        Updates(tmp_path / "u.json", installer, release=lambda version: NEW).update("; rm")
    assert installer.installed == []


def test_it_looks_once_a_day_and_tells_what_the_last_look_found(tmp_path):
    now, looks, looked = [1_000_000.0], [], threading.Event()

    def release(version):
        looks.append(version)
        looked.set()
        return NEW

    updates = Updates(tmp_path / "updates.json", Installer(), release=release, clock=lambda: now[0])
    assert updates.newer() == "" and looked.wait(5)
    for thread in threading.enumerate():
        if thread.name == "wright-release-check":
            thread.join(5)
    assert updates.newer() == "99.0.0" and len(looks) == 1
    now[0] += 21 * 3600
    looked.clear()
    assert updates.newer() == "99.0.0" and looked.wait(5)


def _installation(tmp_path, origin, receipt="", version="1.0", platform="linux"):
    prefix = tmp_path / "tools" / "wright"
    (prefix / "bin").mkdir(parents=True, exist_ok=True)
    (prefix / "uv-receipt.toml").write_text(receipt)
    program = prefix / "bin" / "wright"
    program.write_text(f"#!/bin/sh\necho wright {version}\n")
    program.chmod(0o755)
    found = SimpleNamespace(read_text=lambda name: json.dumps(origin))
    return Installation(prefix, find=lambda: found, platform=platform)


def test_what_was_installed_can_be_installed_once_more(tmp_path):
    def of(origin):
        return _installation(tmp_path, origin).requirement()

    assert of({"url": "https://x/w.whl", "archive_info": {"hashes": {"sha256": "abc"}}}) == "https://x/w.whl#sha256=abc"
    assert of({"url": "https://x/w", "vcs_info": {"vcs": "git", "commit_id": "f00"}}) == "git+https://x/w@f00"
    assert of({"url": "file:///src", "dir_info": {}}) == of({"url": "file:///src", "dir_info": {"editable": True}}) == ""


@pytest.mark.skipif(installation.sys.platform == "win32", reason="runs a shell script")
def test_uv_replaces_it_where_it_was_with_the_same_extras(tmp_path, monkeypatch):
    receipt = (
        '[tool]\nrequirements = [{ name = "wright", extras = ["browser"] }]\n'
        'entrypoints = [{ name = "wright", install-path = "/home/me/programs/wright" }]\n'
    )
    here = _installation(tmp_path, {"url": "https://x/w.whl"}, receipt, version="2.0")
    ran = []
    real = installation.subprocess.run

    def run(command, **options):
        if command[0] != "/bin/uv":
            return real(command, **options)
        ran.append((command, options["env"]))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(installation.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(installation.subprocess, "run", run)
    assert here.install("https://x/new.whl") == "2.0"
    command, env = ran[0]
    assert command == ["/bin/uv", "tool", "install", "--force", "wright[browser] @ https://x/new.whl"]
    assert (env["UV_TOOL_DIR"], env["UV_TOOL_BIN_DIR"]) == (str(tmp_path / "tools"), "/home/me/programs")


def test_a_source_folder_and_a_running_program_on_windows_are_left_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(installation.shutil, "which", lambda name: f"/bin/{name}")
    with pytest.raises(InstallError) as refused:
        _installation(tmp_path, {"url": "file:///src", "dir_info": {"editable": True}}).install("https://x/new.whl")
    assert refused.value.display_code == "error.update_source"
    with pytest.raises(InstallError) as refused:
        _installation(tmp_path, {"url": "https://x/w.whl"}, platform="win32").install("https://x/new.whl")
    assert "tool install --force" in refused.value.display_params["command"]
