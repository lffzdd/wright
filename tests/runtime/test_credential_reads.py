"""Sandboxed commands read the computer's files, but no sign-ins the user has not opened."""
from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

import pytest

from wright.core.true_paths import resolved
from wright.domain.gateway.runtime_types import ExecutionPath
from wright.domain.policy.permission.credentials import credential_paths, is_env_file
from wright.domain.policy.permission.types import InvocationGrant, InvocationIdentity
from wright.infrastructure.runtime import sandbox, sandbox_profile
from wright.infrastructure.runtime.local import LocalExecutionBackend

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Windows opens only the granted folders")
native = pytest.mark.native_sandbox


@pytest.fixture
def home(monkeypatch):
    # Not pytest's folder: on Linux that is in /tmp, which is hidden from commands anyway.
    outer = resolved(tempfile.mkdtemp(prefix="wright-home-", dir="/var/tmp"))
    # In a folder of its own: the search for .env files also looks beside the home,
    # where tests running at the same time keep theirs.
    path = outer / "home"
    path.mkdir()
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "KUBECONFIG", "GH_CONFIG_DIR", "HISTFILE", "CARGO_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(path))
    monkeypatch.setenv("WRIGHT_HOME", str(path / ".wright"))
    sandbox_profile._find_env_files.cache_clear()
    for name in (".ssh/id_ed25519", ".aws/credentials", ".npmrc", ".wright/settings.json", "other/.env", "other/.env.example",
                 "other/readme", "work/.env", "work/readme"):
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(f"content of {name}\n")
    yield path
    shutil.rmtree(outer, ignore_errors=True)


def grant(home: Path, *, readable=(), writable=(), files=(), blocked=(), command=""):
    def paths(values):
        return tuple(ExecutionPath("local", str(value)) for value in values)
    work = home / "work"
    return InvocationGrant(InvocationIdentity("credentials"), "local", paths((work,))[0], frozenset({"shell"}),
                           shell_readable=paths((work, *readable, *writable)), shell_writable=paths((work, *writable)),
                           shell_files=paths(files), blocked_paths=paths(blocked), origin=str(work), command=command, subject=command)


def run(home: Path, command: str, **options) -> str:
    if os.getenv("WRIGHT_SANDBOX_INTEGRATION") != "1":
        pytest.skip("Real native acceptance requires WRIGHT_SANDBOX_INTEGRATION=1")
    work = home / "work"
    allowed = grant(home, command=command, **options)
    handle = LocalExecutionBackend(work, lambda: work).start_shell(command, cwd=allowed.cwd, grant=allowed)
    output, deadline = b"", time.monotonic() + 20
    try:
        while (chunk := handle.read_output(65536)) is not None:
            output += chunk
            assert time.monotonic() < deadline, output
            time.sleep(0.01)
        handle.wait(timeout=5)
    finally:
        handle.terminate(grace_seconds=0)
    return output.decode()


def cat(home: Path, *names: str) -> str:
    return "; ".join(f"cat {shlex.quote(str(home / name))}" for name in names)


def test_only_real_env_files_count():
    assert all(is_env_file(name) for name in (".env", ".env.local", ".ENV", ".envrc", ".env.production"))
    assert not any(is_env_file(name) for name in (".env.example", ".env.local.sample", ".environment", "a.env", "env"))


def test_variables_name_further_places_but_never_the_whole_home(tmp_path):
    keys, elsewhere = tmp_path / "keys", Path("/somewhere/config")
    places = credential_paths(tmp_path, {"KUBECONFIG": f"{keys}/one:{keys}/two", "XDG_CONFIG_HOME": str(elsewhere),
                                         "GNUPGHOME": str(tmp_path), "NETRC": "relative"})
    assert {keys / "one", keys / "two", elsewhere / "gh", tmp_path / ".ssh"} <= set(places)
    assert tmp_path not in places and Path("relative") not in places


def test_a_grant_further_up_opens_no_credential(home):
    assert sandbox_profile.closed_places(grant(home, readable=(home,))).opened == ()
    opened = sandbox_profile.closed_places(grant(home, readable=(home / ".aws",), files=(home / ".npmrc",))).opened
    assert set(opened) == {home / ".aws", home / ".npmrc"}


def test_only_env_files_nobody_opened_are_covered(home):
    assert sandbox_profile.env_files(grant(home)) == (home / "other/.env",)
    assert sandbox_profile.env_files(grant(home, files=(home / "other/.env",))) == ()
    assert sandbox_profile.env_files(grant(home, readable=(home / "other",))) == ()


def test_an_env_file_deleted_since_the_search_is_left_out(home):
    assert sandbox_profile.env_files(grant(home)) == (home / "other/.env",)
    # The search is remembered for minutes; on Linux a cover needs a file to lie on.
    (home / "other/.env").unlink()
    assert sandbox_profile.env_files(grant(home)) == ()


def test_a_file_replaced_by_a_link_is_no_longer_the_authorized_one(home):
    (home / ".npmrc").unlink()
    (home / ".npmrc").symlink_to(home / ".ssh" / "id_ed25519")
    assert sandbox_profile.authorized_files(grant(home, files=(home / ".npmrc",))) == ()


def test_a_linked_credential_folder_is_closed_where_it_really_is(home):
    shutil.move(home / ".ssh", home / "dotfiles")
    (home / ".ssh").symlink_to(home / "dotfiles")
    assert home / "dotfiles" in sandbox_profile.closed_places(grant(home)).places


@native
def test_files_are_readable_and_credentials_are_not(home):
    output = run(home, cat(home, "other/readme", "other/.env.example", "work/.env", ".ssh/id_ed25519", ".aws/credentials", ".npmrc",
                           ".wright/settings.json", "other/.env"))
    assert [line for line in output.splitlines() if line.startswith("content of")] == [
        "content of other/readme", "content of other/.env.example", "content of work/.env"], output


@native
@pytest.mark.parametrize("folder", ["", "other"])
def test_authorizing_a_folder_above_shows_its_env_files_but_no_sign_ins(home, folder):
    output = run(home, cat(home, "other/.env", ".ssh/id_ed25519", ".npmrc"), readable=(home / folder,))
    assert "content of other/.env" in output and "ssh" not in output.replace("/.ssh", "") and "content of .npmrc" not in output, output


@native
def test_what_the_user_opened_is_readable_and_where_tools_look_for_it(home):
    output = run(home, "cat ~/.aws/credentials ~/.npmrc; " + cat(home, "other/.env", ".ssh/id_ed25519") + f"; echo x > {home}/.aws/new",
                 readable=(home / ".aws",), files=(home / ".npmrc", home / "other/.env"))
    assert [line for line in output.splitlines() if line.startswith("content of")] == [
        "content of .aws/credentials", "content of .npmrc", "content of other/.env"], output
    assert not (home / ".aws/new").exists()


@native
def test_opening_one_file_leaves_the_rest_of_its_folder_closed(home):
    (home / ".aws/config").write_text("content of the other one")
    output = run(home, cat(home, ".aws/credentials", ".aws/config"), files=(home / ".aws/credentials",))
    assert "content of .aws/credentials" in output and "the other one" not in output, output


@native
def test_a_deny_rule_wins_over_an_opened_folder(home):
    output = run(home, cat(home, ".aws/credentials", "other/readme"), readable=(home / ".aws",),
                 blocked=(home / ".aws/credentials", home / "other"))
    assert "content of" not in output, output


@native
@pytest.mark.parametrize("trick", [
    "ln {home}/.npmrc copy; cat copy", "cp {home}/.npmrc copy; cat copy", "cp -c {home}/.npmrc copy; cat copy",
    "ln -s {home}/.npmrc copy; cat copy", "mv {home}/.ssh {home}/moved; cat {home}/moved/id_ed25519",
    "mv {home}/.npmrc {home}/moved; cat {home}/moved", "cat {home}/.NPMRC",
])
def test_no_detour_reaches_a_credential(home, trick):
    # The whole home folder is writable here, so only the credentials' own rule stands in the way.
    output = run(home, trick.format(home=home), writable=(home,))
    assert "content of" not in output, output
    assert (home / ".npmrc").exists() and (home / ".ssh/id_ed25519").exists()


@native
def test_nothing_outside_became_writable(home):
    script = f"""
import json
from pathlib import Path
done = {{}}
for name in ("other/new", "other/readme", ".ssh/new", "new"):
    try:
        with open(Path({str(home)!r}) / name, "a") as file:
            file.write("x")
        done[name] = True
    except OSError:
        done[name] = False
print(json.dumps(done))
"""
    (home / "work/try.py").write_text(script)
    interpreter = str(Path(getattr(sys, "_base_executable", sys.executable)).resolve())
    output = run(home, f"{shlex.quote(interpreter)} try.py")
    assert set(json.loads(output.strip().splitlines()[-1]).values()) == {False}, output


@pytest.mark.parametrize("direct", [False, True])
def test_bubblewrap_covers_credentials_after_the_folders_that_hold_them(home, monkeypatch, tmp_path, direct):
    monkeypatch.setattr(sandbox, "_provider", lambda: "/usr/bin/bwrap")
    allowed = replace(grant(home, writable=(home,), files=(home / ".aws/credentials",), blocked=(home / "other",)), network_enabled=direct)
    argv = sandbox.linux_argv("true", allowed, tmp_path, tmp_path / "cwd")

    def at(*mount):
        found = [index for index in range(len(argv)) if tuple(argv[index:index + len(mount)]) == mount]
        return found[0] if found else -1

    # A command with a direct network sees only what it was granted, not the whole computer.
    assert (at("--ro-bind", "/", "/") == -1) == direct
    if direct:
        return
    folder, aws, opened = at("--bind", str(home), str(home)), at("--tmpfs", str(home / ".aws")), \
        at("--ro-bind", str(home / ".aws/credentials"), str(home / ".aws/credentials"))
    assert at("--ro-bind", "/", "/") < folder < aws < opened < at("--remount-ro", str(home / ".aws"))
    assert folder < at("--tmpfs", str(home / ".ssh")) and folder < at("--ro-bind", str(tmp_path / "unreadable"), str(home / ".npmrc"))
    assert folder < at("--tmpfs", str(home / "other"))
    # Nothing is mounted where nothing is: the computer is read-only, so there is no place to make.
    assert str(home / ".gnupg") not in argv
