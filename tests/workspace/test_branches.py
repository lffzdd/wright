"""Changing the branch of the project checkout from the console, with what is not committed there."""

import subprocess

import pytest

from tests.test_worktrees import _git, _repo
from wright.application.session.directory import SessionDirectory, SessionDirectoryError
from wright.common.errors import error_display
from wright.domain.model.workspace.worktree import WorktreeError
from wright.infrastructure.workspace.worktrees import WorktreeManager


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    root = _repo(tmp_path)
    _git(root, "branch", "-M", "main")
    _git(root, "switch", "-q", "-c", "feat/login")
    (root / "tracked.txt").write_text("login\n")
    _git(root, "commit", "-qam", "login")
    _git(root, "switch", "-q", "main")
    return root


def refused(manager, branch, **how):
    with pytest.raises(WorktreeError) as caught:
        manager.switch(branch, **how)
    return error_display(caught.value)[0]


def test_uncommitted_work_goes_along_unless_git_would_lose_it(root):
    manager = WorktreeManager(root)
    (root / "new.txt").write_text("new\n")
    assert manager.switch("feat/login") == "feat/login"
    assert (root / "new.txt").read_text() == "new\n" and (root / "tracked.txt").read_text() == "login\n"

    (root / "tracked.txt").write_text("mine\n")
    assert refused(manager, "main") == "error.switch_conflict"
    assert _git(root, "branch", "--show-current") == "feat/login" and (root / "tracked.txt").read_text() == "mine\n"


def test_a_new_branch_starts_here_and_needs_a_free_and_valid_name(root):
    manager = WorktreeManager(root)
    (root / "tracked.txt").write_text("mine\n")
    assert manager.switch(" fix/cart ", create=True) == "fix/cart"
    assert _git(root, "rev-parse", "HEAD") == _git(root, "rev-parse", "main") and (root / "tracked.txt").read_text() == "mine\n"
    assert refused(manager, "main", create=True) == "error.branch_exists"
    for name in ("two words", "-f", "--detach", "a..b", "@{-1}"):
        assert refused(manager, name, create=True) == "error.branch_name"
    for name in ("nothing", "--detach", "HEAD~0"):
        assert refused(manager, name) == "error.no_such_branch"


def test_a_remote_branch_becomes_a_local_one(root, tmp_path):
    copy = tmp_path / "copy"
    subprocess.run(["git", "clone", "-q", str(root), str(copy)], check=True)
    manager = WorktreeManager(copy)
    assert manager.switch("origin/feat/login") == "feat/login"
    assert _git(copy, "rev-parse", "--abbrev-ref", "feat/login@{upstream}") == "origin/feat/login"
    manager.switch("main")
    assert manager.switch("origin/feat/login") == "feat/login"


def test_a_branch_of_another_directory_says_where_it_is(root):
    manager = WorktreeManager(root)
    made = manager.create("one")
    listed = {item["name"]: item for item in manager.branches()}
    assert listed["wright/one"]["elsewhere"] == made.execution_root.as_posix() and listed["main"]["elsewhere"] == ""
    assert listed["main"]["current"] and listed["main"]["used_at"] > 0
    assert refused(manager, "wright/one") == "error.switch_refused"


def test_nobody_loses_the_branch_they_work_on(root):
    directory = SessionDirectory(root)
    lease = directory.coordinator.acquire(root, kind="turn", holder_id="t", session_id="s", label="a turn")
    try:
        with pytest.raises(SessionDirectoryError) as caught:
            directory.switch_branch("feat/login")
        assert error_display(caught.value)[0] == "error.move_in_use"
    finally:
        lease.release()
    assert directory.switch_branch("feat/login") == "feat/login"
    assert directory.branches()[0]["name"] == "feat/login"
    with pytest.raises(SessionDirectoryError) as caught:
        directory.switch_branch("gone")
    assert error_display(caught.value)[0] == "error.no_such_branch"
