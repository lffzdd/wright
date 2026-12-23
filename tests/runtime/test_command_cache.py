"""Downloads outlast the command that made them, per project, and open nothing else."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

from tests.runtime.test_credential_reads import grant, home, native, run
from wright.core.paths import project_id
from wright.infrastructure.runtime import command_cache, sandbox, sandbox_profile

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Windows commands have no kept downloads")
__all__ = ["home"]


@pytest.fixture
def cache(home):
    return command_cache.project_cache(home / "work")


@pytest.fixture
def scratch(tmp_path):
    folder = tmp_path / "scratch"
    folder.mkdir()
    return folder


def test_the_next_command_of_the_project_finds_the_download_and_another_project_does_not(home, tmp_path):
    homes = []
    for number, project in enumerate((home / "work", home / "work", home / "other")):
        folder = tmp_path / str(number)
        folder.mkdir()
        command_cache.link_into_home(folder, command_cache.project_cache(project))
        homes.append(folder)
    (homes[0] / ".npm/package").write_text("downloaded")
    assert (homes[1] / ".npm/package").read_text() == "downloaded"
    assert not (homes[2] / ".npm/package").exists()


def test_what_a_command_left_in_the_cache_cannot_lead_wright_elsewhere(home, cache, scratch):
    outside = home / "outside"
    outside.mkdir()
    crates = home / ".cargo/registry/cache/index"
    crates.mkdir(parents=True)
    (crates / "a-1.crate").write_text("a")
    for name in ("cargo", "cache", "uv"):
        (cache / name).symlink_to(outside, target_is_directory=True)
    command_cache.link_into_home(scratch, cache)
    command_cache.add_installed(cache, rust=True)
    (home / ".cache/huggingface").mkdir(parents=True)
    (home / ".cache/huggingface/token").write_text("token")
    sandbox_profile.link_authorized_credentials(scratch, grant(home, files=(home / ".cache/huggingface/token",)), cache)
    assert list(outside.iterdir()) == [] and not (scratch / ".cache").exists() and (scratch / ".npm").is_dir()


def test_an_allowed_credential_is_found_inside_a_kept_folder(home, cache, scratch):
    token = home / ".cargo/credentials.toml"
    token.parent.mkdir()
    token.write_text("token")
    command_cache.link_into_home(scratch, cache)
    for _ in range(2):
        sandbox_profile.link_authorized_credentials(scratch, grant(home, files=(token,)), cache)
        assert (scratch / ".cargo/credentials.toml").read_text() == "token"


def test_crates_the_user_downloaded_are_offered_and_followed(home, cache):
    registry = home / ".cargo/registry"
    crates, index = registry / "cache/index", registry / "index/index/.cache/se/rd"
    crates.mkdir(parents=True)
    index.mkdir(parents=True)
    (crates / "serde-1.crate").write_text("one")
    (index / "serde").write_text("versions: 1")
    command_cache.add_installed(cache, rust=False)
    assert not (cache / "cargo/registry").exists()
    command_cache.add_installed(cache, rust=True)
    kept = cache / "cargo/registry"
    assert (kept / "cache/index/serde-1.crate").read_text() == "one"
    assert (kept / "index/index/.cache/se/rd/serde").read_text() == "versions: 1"

    (crates / "serde-1.crate").unlink()
    (crates / "serde-2.crate").write_text("two")
    (index / "serde").write_text("versions: 2")
    later = time.time() + 5
    os.utime(index / "serde", (later, later))
    os.utime(crates, (later, later))
    command_cache.add_installed(cache, rust=True)
    assert sorted(os.listdir(kept / "cache/index")) == ["serde-2.crate"]
    assert (kept / "index/index/.cache/se/rd/serde").read_text() == "versions: 2"


def test_only_caches_nobody_used_for_a_month_are_removed(home, cache):
    old = command_cache.project_cache(home / "other")
    module = old / "go/mod/example"
    module.mkdir(parents=True)
    (module / "a.go").write_text("package a")
    module.chmod(0o500)
    month_ago = time.time() - 31 * 24 * 3600
    os.utime(old, (month_ago, month_ago))
    command_cache.prune()
    assert cache.is_dir() and not old.exists()


def test_a_link_in_place_of_the_cache_is_refused(home):
    (home / "outside").mkdir()
    command_cache.caches_dir().mkdir(parents=True)
    (command_cache.caches_dir() / project_id(home / "work")).symlink_to(home / "outside")
    assert command_cache.project_cache(home / "work") is None


def test_linux_shows_the_cache_inside_wrights_closed_folder(home, cache, scratch, monkeypatch):
    monkeypatch.setattr(sandbox, "_provider", lambda: "/usr/bin/bwrap")
    argv = sandbox.linux_argv("true", grant(home), scratch, scratch / "cwd", cache=cache)
    closed = str(home / ".wright")
    assert argv.index("--tmpfs", argv.index(closed) - 1) < argv.index(str(cache))
    assert argv[argv.index(str(cache)) - 1] == "--bind"


@native
def test_real_commands_keep_downloads_and_cannot_swap_the_folder(home):
    output = run(home, "mkdir -p ~/.cache/uv ~/.cargo/registry && echo kept > ~/.cache/uv/wheel && echo written")
    assert "written" in output, output
    folder = command_cache.caches_dir() / project_id(home / "work")
    output = run(home, f"cat ~/.cache/uv/wheel; mv {folder} {folder}-moved && echo moved; ls {Path(folder).parent.parent}/settings.json "
                       f"&& cat {Path(folder).parent.parent}/settings.json")
    assert "kept" in output and "moved" not in output.splitlines() and "content of" not in output, output
    assert folder.is_dir() and not folder.is_symlink()
