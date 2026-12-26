"""Downloads outlast the command that made them, per project, and open nothing else."""
from __future__ import annotations

import os
import shutil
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


def test_the_next_command_of_the_project_finds_the_download_and_another_project_does_not(home):
    homes = [command_cache.command_home(command_cache.project_cache(project))
             for project in (home / "work", home / "work", home / "other")]
    # The same path too: tools write down where they keep things.
    assert homes[0] == homes[1] != homes[2]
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
    command_cache.add_installed(cache, rust=True)
    (home / ".cache/huggingface").mkdir(parents=True)
    (home / ".cache/huggingface/token").write_text("token")
    kept = sandbox_profile.make_home(scratch, cache, grant(home, files=(home / ".cache/huggingface/token",)), home)
    assert list(outside.iterdir()) == [] and not (kept / ".cache").exists() and (kept / ".npm").is_dir()

    plain = command_cache.command_home(cache)
    shutil.rmtree(plain / ".local")
    (plain / ".local").symlink_to(outside, target_is_directory=True)
    (home / ".gitconfig").write_text("[user]\n\tname = Me\n")
    (plain / ".gitconfig").symlink_to(outside / "written")
    assert sandbox_profile.make_home(scratch, cache, grant(home), home) == plain
    assert list(outside.iterdir()) == []

    shutil.rmtree(plain)
    plain.symlink_to(outside, target_is_directory=True)
    assert sandbox_profile.make_home(scratch, cache, grant(home), home) == scratch
    assert list(outside.iterdir()) == []


def test_an_allowed_credential_is_found_inside_a_kept_folder(home, cache, scratch):
    token = home / ".cargo/credentials.toml"
    token.parent.mkdir()
    token.write_text("token")
    for _ in range(2):
        kept = sandbox_profile.make_home(scratch, cache, grant(home, files=(token,)), home)
        assert (kept / ".cargo/credentials.toml").read_text() == "token"


def test_only_commands_that_may_read_a_credential_find_a_link_to_it(home, cache, scratch):
    (home / ".npmrc").write_text("token")
    allowed = [sandbox_profile.make_home(scratch, cache, grant(home, files=(home / ".npmrc",)), home) for _ in range(2)]
    assert allowed[0] == allowed[1] and (allowed[0] / ".npmrc").read_text() == "token"
    # npm fails at a link to a file that it may not read.
    other = sandbox_profile.make_home(scratch, cache, grant(home), home)
    assert other != allowed[0] and not os.path.lexists(other / ".npmrc")


def test_the_settings_of_commands_stay_and_the_identity_follows_the_users(home, cache, scratch):
    def config(name):
        (home / ".gitconfig").write_text(f"[user]\n\tname = {name}\n")
        return sandbox_profile.make_home(scratch, cache, grant(home), home) / ".gitconfig"

    assert "One" in config("One").read_text()
    file = config("Two")
    assert "Two" in file.read_text() and "One" not in file.read_text()
    file.write_text(file.read_text() + "[alias]\n\tst = status\n")
    assert "st = status" in config("Three").read_text()
    assert [name for name in os.listdir(file.parent) if name.startswith("..git")] == []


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


def test_a_python_that_uv_installed_is_offered_as_a_folder_of_its_own(home, cache):
    # uv takes a link among its versions for no installation: it would download the
    # version again and write through the link into the user's own.
    name = "cpython-3.12.14-linux-x86_64-gnu"
    versions, kept = home / ".local/share/uv/python", cache / "uv/python"
    (versions / name / "bin").mkdir(parents=True)
    (versions / name / "BUILD").write_text("1")
    kept.mkdir(parents=True)
    (kept / name).symlink_to(versions / name)  # as an earlier Wright left it
    command_cache.add_installed(cache, rust=False)
    assert (kept / name).is_dir() and not (kept / name).is_symlink()
    assert sorted(os.listdir(kept / name)) == ["BUILD", "bin"]
    assert (kept / name / "bin").readlink() == versions / name / "bin"

    (kept / "cpython-3.13.1-linux-x86_64-gnu/bin").mkdir(parents=True)  # a command installed this one
    (versions / name / "BUILD").unlink()
    (versions / name / "bin").rmdir()
    (versions / name).rmdir()
    command_cache.add_installed(cache, rust=False)
    assert os.listdir(kept) == ["cpython-3.13.1-linux-x86_64-gnu"]


def test_commands_have_the_users_rust_toolchains_and_can_add_their_own(home, cache, monkeypatch):
    # A project that names a version which is not installed makes rustup download it.
    monkeypatch.delenv("RUSTUP_HOME", raising=False)
    user, kept = home / ".rustup", cache / "rustup"
    for name in ("stable-x", "1.90-x"):
        (user / "toolchains" / name / "bin").mkdir(parents=True)
    (user / "settings.toml").write_text('default_toolchain = "stable-x"\n')
    folder = command_cache.command_home(cache)
    command_cache.add_installed(cache, rust=False)
    assert (folder / ".rustup/toolchains/stable-x").readlink() == user / "toolchains/stable-x"
    assert "stable-x" in (folder / ".rustup/settings.toml").read_text()
    env = sandbox._sandbox_environment(folder, home=folder)
    assert "RUSTUP_HOME" not in env  # its own, below HOME

    (kept / "toolchains/1.95-x/bin").mkdir(parents=True)  # a command installed this one
    shutil.rmtree(user / "toolchains/1.90-x")
    command_cache.add_installed(cache, rust=False)
    assert sorted(os.listdir(kept / "toolchains")) == ["1.95-x", "stable-x"]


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


def _fill(cache, name, megabytes=600):
    """A file that takes the space only on paper; see ``sizes``."""
    folder = cache / name
    folder.mkdir(exist_ok=True)
    (folder / "download").write_text(str(megabytes))
    return folder


@pytest.fixture
def ages(monkeypatch):
    """What each folder holds, and how many days ago the last of it came."""
    days = {}

    def measure(path):
        file = path / "download"
        size = int(file.read_text()) * 1024**2 if file.exists() else 0
        return size, time.time() - days.get(path, 0) * 24 * 3600

    monkeypatch.setattr(command_cache, "_measure", measure)
    return days


def test_over_the_limit_the_project_used_longest_ago_goes_first(home, cache, ages):
    projects = [command_cache.project_cache(home / name) for name in ("older", "old")]
    for path, days in zip((*projects, cache), (9, 5, 0), strict=True):
        ages[_fill(path, "npm")] = days
        os.utime(path, (time.time() - days * 24 * 3600,) * 2)
    command_cache.prune(0)
    command_cache.prune(2)
    assert projects[0].exists()
    command_cache.prune(1)
    assert not projects[0].exists() and not projects[1].exists() and (cache / "npm/download").exists()
    assert os.listdir(command_cache.caches_dir()) == [cache.name]


def test_in_a_project_in_use_only_tools_without_a_recent_download_are_emptied(home, cache, ages):
    crates = home / ".cargo/registry/cache/index"
    crates.mkdir(parents=True)
    (crates / "serde-1.crate").write_text("one")
    command_cache.add_installed(cache, rust=True)
    for name, days in (("cargo", 9), ("npm", 5), ("uv", 0), ("go", 0)):
        ages[_fill(cache, name)] = days
    os.utime(cache)
    command_cache.prune(1)
    # Over the limit still, but today's downloads may be in use.
    assert sorted(name for name in os.listdir(cache) if (cache / name / "download").exists()) == ["go", "uv"]
    kept = command_cache.command_home(cache)
    command_cache.add_installed(cache, rust=True)
    assert (kept / ".cargo/registry/cache/index/serde-1.crate").read_text() == "one"


def test_the_size_counts_a_file_once_and_follows_no_link(home, cache):
    (home / "big").mkdir()
    (home / "big/file").write_bytes(b"x" * 1024**2)
    folder = cache / "npm"
    folder.mkdir()
    (folder / "a").write_bytes(b"x" * 1024**2)
    os.link(folder / "a", folder / "b")
    (folder / "out").symlink_to(home / "big", target_is_directory=True)
    size, changed = command_cache._measure(folder)
    assert 1024**2 <= size < 1.5 * 1024**2 and time.time() - changed < 60
    (cache / "uv").symlink_to(home / "big", target_is_directory=True)
    assert command_cache._measure(cache / "uv")[0] == 0


def test_what_an_ended_wright_had_begun_to_remove_is_finished(home, cache):
    left = command_cache.caches_dir() / ".removing-1"
    (left / "npm").mkdir(parents=True)
    command_cache.prune()
    assert not left.exists() and cache.is_dir()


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


@native
def test_a_home_folder_keeps_its_path_and_what_tools_wrote_there(home):
    output = run(home, "echo ~ > where && git config --global alias.st status && mkdir ~/.tool && echo set > ~/.tool/settings; touch ~/../../x")
    assert "not permitted" in output or "denied" in output or "Read-only" in output, output
    output = run(home, "[ \"$(cat where)\" = ~ ] && cat ~/.tool/settings && git config --global alias.st && pwd")
    assert "set" in output and "status" in output, output


@native
def test_a_program_an_earlier_command_installed_is_found_after_the_users_own(home):
    script = "printf '#!/bin/sh\\necho installed' > {0} && chmod +x {0}"
    run(home, "mkdir -p ~/.local/bin && " + " && ".join(script.format(f"~/.local/bin/{name}") for name in ("newtool", "ls")))
    output = run(home, "newtool; ls -d /")
    assert output.split() == ["installed", "/"], output


@native
@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("node"), reason="how macOS reports changed files")
def test_a_development_server_can_watch_files(home):
    (home / "work/watch.js").write_text(
        "const fs = require('fs')\n"
        "const watcher = fs.watch('.', { recursive: true }, () => { console.log('changed'); process.exit(0) })\n"
        "watcher.on('error', error => { console.log(error.code); process.exit(1) })\n"
        "setInterval(() => fs.writeFileSync('seen', String(Date.now())), 200)\n"
        "setTimeout(() => process.exit(2), 8000)\n"
    )
    assert run(home, "node watch.js").strip() == "changed"


@pytest.fixture
def wheels(home, monkeypatch):
    """The user's uv cache: package, version and tag, what it needs, in the order they came."""
    if sys.platform != "darwin":
        pytest.skip("only APFS makes free copies")
    for name in ("UV_CACHE_DIR", "XDG_CACHE_HOME"):
        monkeypatch.delenv(name, raising=False)
    packages = home / ".cache/uv"
    (packages / "simple-v25/pypi").mkdir(parents=True)
    came = iter(range(1, 100))

    def add(name, version, tag="py3-none-any", needs=""):
        number = next(came)
        unpacked, folder = packages / f"archive-v0/{name}{number}", packages / "wheels-v6/pypi" / name
        info = unpacked / f"{name}-{version}.dist-info"
        info.mkdir(parents=True)
        folder.mkdir(parents=True, exist_ok=True)
        (unpacked / f"{name}.py").write_text(version)
        (info / "METADATA").write_text(f"Name: {name}\n{needs}\n\nRequires-Dist: only-in-the-text\n")
        link = folder / f"{version}-{tag}"
        link.symlink_to(f"../../../archive-v0/{unpacked.name}")
        os.utime(link, (number, number), follow_symlinks=False)
        (folder / f"{version}-{tag}.http").write_text("where")
        (folder / f"{version}-{tag}.lock").write_text("")
        (packages / f"simple-v25/pypi/{name}.rkyv").write_text("versions")
    return add


def _offered(cache):
    return sorted(f"{path.parent.name} {path.name}" for path in (cache / "cache/uv/wheels-v6/pypi").glob("*/*") if path.is_symlink())


def test_wheels_the_user_downloaded_are_offered_to_those_who_ask_for_them(home, cache, wheels):
    wheels("web", "1.0", needs='Requires-Dist: Tool_Kit>=1\nRequires-Dist: extra-one; extra == "all"')
    wheels("tool-kit", "2.0", "cp312-cp312-macosx_11_0_arm64")
    wheels("tool-kit", "2.1", "cp313-cp313-macosx_11_0_arm64")
    wheels("tool-kit", "2.2", "cp313-cp313-macosx_11_0_arm64")
    for name in ("extra-one", "only-in-the-text", "other"):
        wheels(name, "1.0")
    command_cache.add_packages(cache, "uv run --with web python app.py", [home / "work"])
    assert _offered(cache) == ["tool-kit 2.0-cp312-cp312-macosx_11_0_arm64", "tool-kit 2.2-cp313-cp313-macosx_11_0_arm64", "web 1.0-py3-none-any"]

    kept = cache / "cache/uv"
    module = kept / "wheels-v6/pypi/web/1.0-py3-none-any/web.py"
    assert module.read_text() == "1.0" and (kept / "simple-v25/pypi/web.rkyv").read_text() == "versions"
    assert not list(kept.glob("**/*.lock")) and not list(kept.glob("archive-v0/.*"))
    # Folders of its own, not links: uv can only clone from links, and commands may change what they have.
    assert not any(path.is_symlink() for path in (kept / "archive-v0").iterdir())
    module.write_text("changed by a command")
    command_cache.add_packages(cache, "uv run --with web python app.py", [home / "work"])
    assert module.read_text() == "changed by a command"
    assert (home / ".cache/uv/archive-v0/web1/web.py").read_text() == "1.0"


def test_a_lock_file_says_which_version_is_offered(home, cache, wheels):
    wheels("web", "1.0")
    wheels("web", "2.0")
    (home / "work/uv.lock").write_text('[[package]]\nname = "web"\nversion = "1.0"\n')
    command_cache.add_packages(cache, "uv sync", [home / "work"])
    assert _offered(cache) == ["web 1.0-py3-none-any"]


def test_wheels_go_nowhere_a_command_may_have_led_them(home, cache, wheels):
    wheels("web", "1.0")
    outside = home / "outside"
    outside.mkdir()
    (cache / "cache").symlink_to(outside, target_is_directory=True)
    command_cache.add_packages(cache, "uv run --with web x", [home / "work"])
    assert list(outside.iterdir()) == []


def test_archives_the_users_npm_has_are_offered_for_a_lock_file(home, cache, monkeypatch):
    import base64
    import hashlib

    for name in ("npm_config_cache", "NPM_CONFIG_CACHE"):
        monkeypatch.delenv(name, raising=False)
    content, checksums = home / ".npm/_cacache/content-v2/sha512", {}
    for name in ("locked", "other"):
        digest = hashlib.sha512(name.encode()).digest()
        checksums[name] = base64.b64encode(digest).decode()
        file = content / digest.hex()[:2] / digest.hex()[2:4] / digest.hex()[4:]
        file.parent.mkdir(parents=True)
        file.write_text(name)
    (home / "work/web").mkdir()
    (home / "work/web/package-lock.json").write_text(
        f'{{"a": {{"integrity": "sha512-{checksums["locked"]}"}}, "b": {{"integrity": "sha512-AAAA"}}, "c": {{"integrity": "sha512-../x"}}}}')

    def offered():
        return [path.read_text() for path in (cache / "npm").glob("_cacache/content-v2/**/*") if path.is_file()]

    command_cache.add_packages(cache, "npm ci", [home / "work"])
    command_cache.add_packages(cache, "cat web/package-lock.json", [home / "work"])
    assert offered() == []
    for _ in range(2):
        command_cache.add_packages(cache, "cd web && npm ci", [home / "work"])
        assert offered() == ["locked"]


def test_a_project_file_that_cannot_be_read_at_once_is_skipped(tmp_path):
    from wright.infrastructure.runtime.project_folders import folders_of, project_text

    os.mkfifo(tmp_path / "uv.lock")
    assert project_text(tmp_path / "uv.lock") == project_text(tmp_path / "missing") == ""
    (tmp_path / "web").mkdir()
    assert folders_of("npm --prefix ./web ci . ..", [tmp_path]) == (tmp_path, tmp_path / "web")
    assert folders_of(f"cd {tmp_path}/web && npm ci", [tmp_path]) == (tmp_path, tmp_path / "web")


@pytest.mark.parametrize(("command", "expected"), [
    ("uv sync", True), ("cd a&&uvx ruff", True), ("/opt/homebrew/bin/uv sync", True), ("cat uv.lock", False), ("echo uv-build", False), ("make test", False),
])
def test_commands_that_use_uv(command, expected):
    from wright.infrastructure.runtime.uv_packages import uses_uv

    assert uses_uv(command) is expected
