"""Moving a session between the project checkout and a worktree, without losing any of its work."""

import subprocess

import pytest

from tests.test_worktrees import _git, _repo
from wright.domain.model.workspace.project import ProjectContext
from wright.domain.model.workspace.worktree import WorktreeError
from wright.infrastructure.workspace import handoff
from wright.infrastructure.workspace.worktrees import WorktreeManager


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    line_endings(monkeypatch, "false")  # Git for Windows turns it on, and these tests compare every byte
    root = _repo(tmp_path)
    (root / ".gitignore").write_text(".env\nnode_modules/\n")
    (root / "gone.txt").write_text("gone\n")
    _git(root, "add", ".")
    _git(root, "commit", "-m", "more")
    return root


def line_endings(monkeypatch, converted):
    for name, value in (("COUNT", "1"), ("KEY_0", "core.autocrlf"), ("VALUE_0", converted)):
        monkeypatch.setenv(f"GIT_CONFIG_{name}", value)


@pytest.fixture
def worktrees(root):
    return WorktreeManager(root)


def work_in(folder):
    """One change of each kind: staged, staged and changed again, deleted, new, new in a folder."""
    (folder / "tracked.txt").write_text("staged\n")
    (folder / "added.txt").write_text("added\n")
    _git(folder, "add", "tracked.txt", "added.txt")
    (folder / "tracked.txt").write_text("staged\nand changed\n")
    (folder / "gone.txt").unlink()
    (folder / "new").mkdir()
    (folder / "new" / "文件 1.bin").write_bytes(b"\0\xff\r\n")
    return state(folder)


def state(folder):
    files = {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*") if path.is_file() and ".git" not in path.relative_to(folder).parts
    }
    status = subprocess.run(["git", "-C", str(folder), "status", "--porcelain"], capture_output=True, text=True, check=True).stdout
    return files, status, _git(folder, "diff", "--cached")


def clean(folder):
    return _git(folder, "status", "--porcelain") == ""


def test_the_work_goes_to_the_checkout_and_back(root, worktrees):
    main = _git(root, "branch", "--show-current")
    made = worktrees.create("one")
    (made.execution_root / "node_modules").mkdir()
    (made.execution_root / "node_modules" / "dep").write_text("installed")
    (made.execution_root / "tracked.txt").write_text("committed\n")
    _git(made.execution_root, "commit", "-qam", "work")
    before = work_in(made.execution_root)
    before[0].pop("node_modules/dep")

    here = worktrees.move("one", made, "local")

    assert (here.execution_root, here.environment, here.branch_name) == (root, "local", "wright/one")
    assert here.base_commit == made.base_commit
    assert state(root) == before and _git(root, "branch", "--show-current") == "wright/one"
    assert clean(made.execution_root) and (made.execution_root / "node_modules" / "dep").is_file()

    (root / "added.txt").write_text("more\n")
    changed = state(root)
    back = worktrees.move("one", here, "worktree")

    assert back == made
    assert clean(root) and _git(root, "branch", "--show-current") == main
    files, *rest = state(back.execution_root)
    files.pop("node_modules/dep")
    assert (files, *rest) == changed


def test_a_session_of_the_checkout_takes_its_work_to_a_new_worktree(root, worktrees):
    main = _git(root, "branch", "--show-current")
    before = work_in(root)
    (root / ".env").write_text("KEY=1")
    moved = worktrees.move("two", ProjectContext.local(root), "worktree")
    assert state(moved.execution_root) == before
    assert clean(root) and (root / ".env").is_file() and _git(root, "branch", "--show-current") == main
    assert (moved.branch_name, moved.base_branch) == ("wright/two", main)


def test_how_worktrees_are_prepared_stays_with_the_project(root, worktrees):
    (root / ".wright").mkdir()
    (root / ".wright" / "worktrees.json").write_text("{}")
    (root / ".worktreeinclude").write_text(".env\n")
    (root / "new.txt").write_text("new")
    moved = worktrees.move("two", ProjectContext.local(root), "worktree")
    assert (root / ".wright" / "worktrees.json").is_file() and (root / ".worktreeinclude").is_file()
    assert _git(moved.execution_root, "status", "--porcelain") == "?? new.txt"


def test_the_work_can_stay_where_it_is(root, worktrees):
    before = work_in(root)
    moved = worktrees.move("two", ProjectContext.local(root), "worktree", carry=False)
    assert state(root) == before and clean(moved.execution_root)


def refused(worktrees, session_id, context, environment, code, **options):
    with pytest.raises(WorktreeError) as caught:
        worktrees.move(session_id, context, environment, **options)
    assert caught.value.display_code == code


def test_changes_in_the_checkout_are_not_mixed_with_the_session_s(root, worktrees):
    made = worktrees.create("one")
    work = work_in(made.execution_root)
    (root / "tracked.txt").write_text("mine\n")
    mine = state(root)
    refused(worktrees, "one", made, "local", "error.move_dirty")
    assert state(root) == mine and state(made.execution_root) == work


@pytest.mark.parametrize("step", ["switch", "read-tree"])
def test_a_move_that_fails_halfway_leaves_both_as_they_were(root, worktrees, monkeypatch, step):
    main = _git(root, "branch", "--show-current")
    made = worktrees.create("one")
    work = work_in(made.execution_root)
    git, failed = handoff._git, []

    def failing(folder, *args, **options):
        if folder == root and args[0] == step and not failed:
            failed.append(args)
            raise WorktreeError("no space left")
        return git(folder, *args, **options)

    monkeypatch.setattr(handoff, "_git", failing)
    with pytest.raises(WorktreeError, match="no space"):
        worktrees.move("one", made, "local")
    assert failed and state(made.execution_root) == work
    assert _git(made.execution_root, "branch", "--show-current") == "wright/one"
    assert clean(root) and _git(root, "branch", "--show-current") == main


def test_a_new_worktree_goes_again_when_the_work_cannot_leave(root, worktrees, monkeypatch):
    before = work_in(root)

    def refuse(*_args):
        raise WorktreeError("changed since")

    monkeypatch.setattr(handoff, "_clear", refuse)
    with pytest.raises(WorktreeError, match="changed since"):
        worktrees.move("two", ProjectContext.local(root), "worktree")
    assert state(root) == before and not worktrees.path_of("two").exists()
    assert _git(root, "branch", "--list", "wright/two") == ""


def test_a_file_that_changed_since_it_was_kept_stops_the_move(root):
    before = work_in(root)
    kept = handoff._keep(root, "x")
    (root / "added.txt").write_text("typed meanwhile\n")
    with pytest.raises(WorktreeError):
        handoff._clear(root, kept)
    files, _status, staged = state(root)
    assert files == {**before[0], "added.txt": b"typed meanwhile\n"} and staged == before[2]


def test_nothing_moves_during_a_merge(root, worktrees):
    made = worktrees.create("one")
    (root / ".git" / "MERGE_HEAD").write_text(_git(root, "rev-parse", "HEAD"))
    refused(worktrees, "one", made, "local", "error.move_midway")
    refused(worktrees, "two", ProjectContext.local(root), "worktree", "error.move_midway")


def test_a_checkout_on_another_branch_keeps_its_changes(root, worktrees):
    main = _git(root, "branch", "--show-current")
    here = worktrees.move("one", worktrees.create("one"), "local")
    _git(root, "switch", "-q", main)
    (root / "tracked.txt").write_text("mine\n")
    refused(worktrees, "one", here, "worktree", "error.move_other_branch")
    back = worktrees.move("one", here, "worktree", carry=False)
    assert (root / "tracked.txt").read_text() == "mine\n" and clean(back.execution_root)


def test_new_files_of_the_checkout_stay_when_a_session_comes_and_goes(root, worktrees):
    (root / "my notes.txt").write_text("mine")
    here = worktrees.move("one", worktrees.create("one"), "local")
    assert (root / "my notes.txt").read_text() == "mine"
    (root / "session.txt").write_text("its")
    back = worktrees.move("one", here, "worktree")
    assert _git(root, "status", "--porcelain") == '?? "my notes.txt"'
    assert _git(back.execution_root, "status", "--porcelain") == "?? session.txt"


def test_a_new_file_in_the_way_stops_the_move(root, worktrees):
    made = worktrees.create("one")
    (made.execution_root / "same.txt").write_text("its")
    (root / "same.txt").write_text("mine")
    refused(worktrees, "one", made, "local", "error.move_refused")
    assert (root / "same.txt").read_text() == "mine" and (made.execution_root / "same.txt").read_text() == "its"
    assert _git(made.execution_root, "branch", "--show-current") == "wright/one"


def test_the_way_back_works_when_the_worktree_was_deleted(root, worktrees):
    made = worktrees.create("one")
    here = worktrees.move("one", made, "local")
    subprocess.run(["rm", "-r", str(made.execution_root)], check=True)
    before = work_in(root)
    assert state(worktrees.move("one", here, "worktree").execution_root) == before


def test_what_was_left_behind_goes_unless_somebody_worked_there(root, worktrees):
    for name, edited in (("one", False), ("two", True)):
        made = worktrees.create(name)
        worktrees.move(name, made, "local")
        if edited:
            (made.execution_root / "note.txt").write_text("mine")
        worktrees.remove_left_behind(name)
        assert made.execution_root.exists() is edited


def test_the_work_arrives_when_git_converts_line_endings(root, worktrees, monkeypatch):
    line_endings(monkeypatch, "true")
    made = worktrees.create("one")
    files, status, staged = work_in(made.execution_root)
    worktrees.move("one", made, "local")
    moved = state(root)
    # Git writes text as the setting says, and leaves a binary file alone.
    assert {name: text.replace(b"\r\n", b"\n") for name, text in moved[0].items()} == {
        name: text.replace(b"\r\n", b"\n") for name, text in files.items()
    }
    assert moved[0]["new/文件 1.bin"] == b"\0\xff\r\n" and moved[1:] == (status, staged)
