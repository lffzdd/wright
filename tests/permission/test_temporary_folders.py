"""Every session has a temporary folder of its own; ``/tmp`` is open unless something important lives there."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.permission_helpers import memory_permissions
from wright.application.composition import settings as wiring
from wright.core import temp_files
from wright.domain.model.session import Session
from wright.domain.model.tool import AccessTarget, ToolAccess, ToolCall
from wright.domain.policy.permission.scope import AccessScope, PathClass
from wright.domain.policy.permission.settings import PermissionRule, PermissionSettings
from wright.domain.policy.permission.types import PermissionSubject

posix = pytest.mark.skipif(sys.platform == "win32", reason="POSIX folders")


@pytest.fixture(autouse=True)
def own_parent(tmp_path, monkeypatch):
    parent = (tmp_path / "temporary").resolve()
    parent.mkdir()
    monkeypatch.setattr(temp_files, "_parent", lambda: parent)


@pytest.fixture
def project(tmp_path):
    path = tmp_path / "project"
    path.mkdir()
    return path


@pytest.fixture
def shared(tmp_path, monkeypatch):
    path = (tmp_path / "shared").resolve()
    path.mkdir()
    monkeypatch.setattr(wiring, "shared_temp", lambda: path)
    return path


def _decide(service, session, target: Path, operation="file_write"):
    access = ToolAccess(frozenset({operation}), (AccessTarget("path", str(target), operation, kind="file"),), str(target))
    subject = PermissionSubject("write", False, lambda _args: access, lambda _args: None, lambda _args, _cwd: {})
    return service.authorize(session, ToolCall("write", {"path": str(target)}, "c"), subject,
                             backend=service.backend_factory(session.workspace_dir, session.get_cwd)).resolution


def test_the_session_folder_is_kept_and_private(project, shared):
    service, session = memory_permissions(PermissionSettings(), project), Session.create("goal", project, session_id="s1")
    scope = service.snapshot(session).scope
    own = Path(scope.temporary[0])
    assert own == temp_files.session_temp("s1") and Path(scope.temporary[1]) == shared
    assert scope.classify(own / "a") is PathClass.IN_GRANTED and scope.can_write(own / "a")
    (own / "note").write_text("kept")
    again = memory_permissions(PermissionSettings(), project).snapshot(Session.create("goal", project, session_id="s1")).scope
    assert Path(again.temporary[0], "note").read_text() == "kept"
    if os.name == "posix":
        assert own.stat().st_mode & 0o077 == 0


def test_a_removed_folder_comes_back(project):
    service, session = memory_permissions(PermissionSettings(), project), Session.create("goal", project, session_id="s1")
    own = Path(service.snapshot(session).scope.temporary[0])
    own.rmdir()
    assert Path(service.snapshot(session).scope.temporary[0]).is_dir()


def test_file_tools_write_there_without_asking_but_not_to_other_places(project, shared, tmp_path):
    service, session = memory_permissions(PermissionSettings(), project), Session.create("goal", project, session_id="s1")
    own = Path(service.snapshot(session).scope.temporary[0])
    assert _decide(service, session, own / "a.txt").reason_code == "permission.session_temp"
    assert _decide(service, session, shared / "a.txt").decision != "allow"  # asks like the project does
    assert _decide(service, session, tmp_path / "elsewhere").decision != "allow"
    assert _decide(service, session, temp_files.session_temp("s2") / "a.txt").decision != "allow"


def test_accept_edits_covers_shared_tmp(project, shared):
    service, session = memory_permissions(PermissionSettings(mode="acceptEdits"), project), Session.create("goal", project, session_id="s1")
    assert _decide(service, session, shared / "a.txt").decision == "allow"


@pytest.mark.parametrize("effect", ["deny", "ask"])
def test_rules_still_come_first(project, effect):
    rule = PermissionRule("write")
    service, session = memory_permissions(PermissionSettings(**{effect: [rule]}), project), Session.create("goal", project, session_id="s1")
    own = Path(service.snapshot(session).scope.temporary[0])
    assert _decide(service, session, own / "a.txt").decision != "allow"


def test_plan_mode_still_refuses(project):
    service, session = memory_permissions(PermissionSettings(mode="plan"), project), Session.create("goal", project, session_id="s1")
    own = Path(service.snapshot(session).scope.temporary[0])
    assert _decide(service, session, own / "a.txt").decision == "deny"


@pytest.mark.parametrize("inside", ["origin", "protected", "own"])
def test_shared_tmp_stays_closed_when_something_important_is_in_it(tmp_path, monkeypatch, inside):
    shared = (tmp_path / "shared").resolve()
    shared.mkdir()
    monkeypatch.setattr(wiring, "shared_temp", lambda: shared)
    if inside == "own":
        monkeypatch.setattr(temp_files, "_parent", lambda: shared)
    apart = {"origin": (shared / "project",), "protected": (tmp_path, shared / "wright-state"), "own": (tmp_path / "p",)}[inside]
    assert shared not in wiring.TemporaryRoots()("s1", apart)


def test_the_setting_closes_shared_tmp(project, shared, monkeypatch):
    monkeypatch.setenv("WRIGHT_SANDBOX_SHARED_TMP", "0")
    scope = memory_permissions(PermissionSettings(), project).snapshot(Session.create("goal", project, session_id="s1")).scope
    assert len(scope.temporary) == 1


def test_a_child_uses_the_folder_of_its_root_session(project):
    service, root, child = memory_permissions(PermissionSettings(), project), Session.create("goal", project, session_id="root"), Session.create("goal", project, session_id="child")
    child.authorization.bind_parent(root.authorization)
    assert service.snapshot(child).scope.temporary == service.snapshot(root).scope.temporary


def test_remembered_commands_match_in_every_session():
    root = Path(__file__).anchor  # "/w" alone is not absolute on Windows
    work, temporary = Path(root, "w"), Path(root, "t")

    def key(name):
        return AccessScope(work, temporary=(temporary / name,)).shell_fingerprint("sandbox")
    assert key("one") == key("two") == AccessScope(work).shell_fingerprint("sandbox")


@posix
def test_a_planted_link_or_open_folder_is_not_used(tmp_path, monkeypatch):
    parent, target = tmp_path / "t", tmp_path / "target"
    parent.mkdir()
    target.mkdir()
    monkeypatch.setattr(temp_files, "_parent", lambda: parent)
    usual = parent / f"wright-{os.getuid()}"
    usual.symlink_to(target)
    base = temp_files.temp_base()
    assert base != usual and base == temp_files.temp_base()
    (base / "sessions").mkdir(mode=0o700)
    (base / "sessions" / "s1").symlink_to(target)
    with pytest.raises(OSError):
        temp_files.session_temp("s1")
    usual.unlink()
    usual.mkdir()
    usual.chmod(0o777)
    assert temp_files.temp_base() == base


@pytest.mark.parametrize("name", ["", "../x", "a/b", ".", "run:1"])
def test_session_ids_cannot_leave_the_folder(name):
    path = temp_files.session_temp(name)
    assert path.parent == temp_files.temp_base() / "sessions" and path.name not in {"", ".", ".."}
    temp_files.delete_session_temp(name)
    assert not path.exists() and path.parent.is_dir()


def test_old_folders_are_removed_and_current_ones_stay():
    old, fresh, mine = (temp_files.session_temp(name) for name in ("old", "fresh", "mine"))
    week = time.time() - 8 * 24 * 3600
    os.utime(old, (week, week))
    os.utime(mine, (week, week))
    temp_files.prune_session_temps(keep="mine")
    assert not old.exists() and fresh.is_dir() and mine.is_dir()
    temp_files.delete_session_temp("fresh")
    assert not fresh.exists()


@posix
def test_wright_keeps_its_own_files_out_of_shared_tmp(tmp_path, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr("tempfile.tempdir", "/tmp")
    if not os.access("/var/tmp", os.W_OK):
        pytest.skip("needs /var/tmp")
    assert not temp_files._parent().is_relative_to(temp_files.shared_temp())


@pytest.mark.skipif(sys.platform != "darwin", reason="the long folder is what macOS gives each account")
def test_programs_can_put_a_socket_in_the_session_folder(monkeypatch):
    """tsx listens at TMPDIR/tsx-501/12345.pipe; macOS allows 103 characters."""
    monkeypatch.undo()
    monkeypatch.setattr(temp_files.tempfile, "gettempdir", lambda: os.confstr(65537))
    assert len(str(temp_files.temp_base() / "sessions" / ("a" * 12) / "some-program" / "12345.sock")) < 80
    assert not temp_files.temp_base().is_relative_to(temp_files.shared_temp())
    monkeypatch.setattr(temp_files.tempfile, "gettempdir", lambda: str(Path.home()))
    assert temp_files._parent() == Path.home().resolve()  # a place the user chose stays


@posix
def test_what_a_killed_wright_left_behind_goes_after_a_day(monkeypatch):
    ended = subprocess.Popen(["true"])
    ended.wait()
    mine = temp_files.private_directory("wright-command-")
    monkeypatch.setattr(temp_files.os, "getpid", lambda: ended.pid)
    left = temp_files.private_directory("wright-command-")
    (left / "command.sh").write_text("curl -H 'Authorization: secret'")
    temp_files.prune_session_temps()
    assert left.exists() and mine.exists()
    for path in (left, mine):
        os.utime(path.parent, (time.time() - 2 * 86400,) * 2)
    temp_files.prune_session_temps()
    assert not left.exists() and mine.exists()


@posix
@pytest.mark.parametrize("how", ["deleted", "unused"])
def test_a_folder_with_read_only_files_goes_too(how):
    """Go makes the folders of the modules it downloads read-only."""
    own = temp_files.session_temp("s1")
    module = own / "go" / "mod" / "example.org"
    module.mkdir(parents=True)
    (module / "go.mod").write_text("module example.org")
    module.chmod(0o500)
    module.parent.chmod(0o500)
    if how == "deleted":
        temp_files.delete_session_temp("s1")
    else:
        os.utime(own, (0, 0))
        temp_files.prune_session_temps()
    assert not own.exists()


@pytest.mark.skipif(sys.platform != "darwin", reason="only there do files take the group of their folder")
def test_files_of_a_session_get_the_persons_own_group():
    own = temp_files.session_temp("s1")
    others = next((group for group in os.getgroups() if group != os.getgid()), None)
    if others is None:
        pytest.skip("this account is in one group only")
    os.chown(own, -1, others)
    made = temp_files.session_temp("s1") / "a"
    made.write_text("")
    assert made.stat().st_gid == os.getgid()
