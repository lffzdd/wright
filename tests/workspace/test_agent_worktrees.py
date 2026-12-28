"""A subagent's own worktree: what it starts with, and how its changes come back."""

import os
import subprocess
from pathlib import Path

import pytest

from wright.domain.gateway.agent_worktrees import MergeConflict
from wright.domain.model.workspace.worktree import WorktreeError
from wright.infrastructure.workspace.agent_worktrees import (
    GitAgentWorktrees,
    _index_like,
)


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "T")
    git(root, "config", "core.autocrlf", "false")
    write(root, "app.py", "one\ntwo\nthree\nfour\nfive\nsix\nseven\n")
    write(root, "old.py", "old\n")
    write(root, ".gitignore", "secret.txt\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "start")
    return root


@pytest.fixture
def worktrees(project):
    return GitAgentWorktrees(project, lambda: ("", "none"))


def write(root, name, text):
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text, encoding="utf-8", newline="")


def read(root, name):
    return (root / name).read_text(encoding="utf-8")


def test_it_starts_from_what_is_there_now_committed_or_not(project, worktrees):
    write(project, "app.py", "changed\n")
    write(project, "new.py", "new\n")
    before = git(project, "status", "--porcelain")

    made = worktrees.create(project, "s1-a1")

    assert read(made.execution_root, "app.py") == "changed\n" and read(made.execution_root, "new.py") == "new\n"
    assert git(project, "status", "--porcelain") == before
    # That is where it starts, not something it did.
    assert worktrees.changed_files(made) == []


def test_two_change_the_same_file_in_different_places(project, worktrees):
    first, second = worktrees.create(project, "s1-a1"), worktrees.create(project, "s1-a2")
    write(first.execution_root, "app.py", read(project, "app.py").replace("one", "ONE"))
    write(second.execution_root, "app.py", read(project, "app.py").replace("seven", "SEVEN"))
    assert read(project, "app.py").startswith("one\n")

    for made in (first, second):
        outcome = worktrees.merge(made, project, mark_conflicts=False)
        assert outcome.applied and outcome.merged == ("app.py",) and not outcome.conflicts

    assert read(project, "app.py") == "ONE\ntwo\nthree\nfour\nfive\nsix\nSEVEN\n"
    assert git(project, "diff", "--cached", "--name-only") == ""


def test_the_same_line_is_a_conflict_that_changes_nothing_until_it_is_asked_for(project, worktrees):
    first, second = worktrees.create(project, "s1-a1"), worktrees.create(project, "s1-a2")
    for made, word in ((first, "first"), (second, "second")):
        write(made.execution_root, "app.py", read(project, "app.py").replace("four", word))
    write(second.execution_root, "extra.py", "extra\n")
    worktrees.merge(first, project, mark_conflicts=False)

    refused = worktrees.merge(second, project, mark_conflicts=False)
    assert not refused.applied and [item.path for item in refused.conflicts] == ["app.py"]
    assert "first" in read(project, "app.py") and "second" not in read(project, "app.py")
    assert not (project / "extra.py").exists()

    marked = worktrees.merge(second, project, mark_conflicts=True)
    assert marked.conflicts == (MergeConflict("app.py", "both_changed", marked=True),)
    assert "<<<<<<< main conversation\nfirst\n=======\nsecond\n>>>>>>> subagent\n" in read(project, "app.py")
    assert read(project, "extra.py") == "extra\n"


def test_new_deleted_committed_and_nested_files_come_back(project, worktrees):
    made = worktrees.create(project, "s1-a1")
    write(made.execution_root, "deep/er/new.py", "new\n")
    (made.execution_root / "old.py").unlink()
    git(made.execution_root, "add", "-A")
    git(made.execution_root, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qm", "its own commit")
    write(made.execution_root, "after.py", "after\n")

    outcome = worktrees.merge(made, project, mark_conflicts=False)

    assert set(outcome.merged) == {"deep/er/new.py", "old.py", "after.py"}
    assert read(project, "deep/er/new.py") == "new\n" and not (project / "old.py").exists()
    assert git(project, "log", "--oneline").count("\n") == 0


def test_a_file_one_side_deleted_and_the_other_changed_stays_as_it_is_here(project, worktrees):
    made = worktrees.create(project, "s1-a1")
    write(made.execution_root, "old.py", "changed there\n")
    (made.execution_root / "app.py").unlink()
    (project / "old.py").unlink()
    write(project, "app.py", "changed here\n")

    outcome = worktrees.merge(made, project, mark_conflicts=True)

    assert {(item.path, item.kind, item.marked) for item in outcome.conflicts} == {
        ("old.py", "deleted_here", False), ("app.py", "deleted_there", False),
    }
    assert read(project, "app.py") == "changed here\n" and not (project / "old.py").exists()


def test_binary_files_are_never_mixed(project, worktrees):
    (project / "logo.bin").write_bytes(b"\0\1\2")
    made = worktrees.create(project, "s1-a1")
    (made.execution_root / "logo.bin").write_bytes(b"\0there")
    (project / "logo.bin").write_bytes(b"\0here")

    [conflict] = worktrees.merge(made, project, mark_conflicts=True).conflicts

    assert conflict.path == "logo.bin" and not conflict.marked
    assert (project / "logo.bin").read_bytes() == b"\0here"


def test_a_file_git_ignores_here_is_not_written_over(project, worktrees):
    made = worktrees.create(project, "s1-a1")
    write(project, "secret.txt", "mine\n")
    write(made.execution_root, "secret.txt", "theirs\n")
    git(made.execution_root, "add", "-f", "secret.txt")

    with pytest.raises(WorktreeError, match="ignored by Git"):
        worktrees.merge(made, project, mark_conflicts=True)
    assert read(project, "secret.txt") == "mine\n"


def test_removing_leaves_the_work_on_its_branch_only_when_asked(project, worktrees):
    first, second = worktrees.create(project, "s1-a1"), worktrees.create(project, "s1-a2")
    write(first.execution_root, "app.py", "kept\n")

    worktrees.remove(first, keep_work=True)
    worktrees.remove(second)

    assert not first.execution_root.exists() and not second.execution_root.exists()
    assert git(project, "show", "wright/s1-a1:app.py") == "kept"
    assert git(project, "branch", "--list", "wright/s1-a2") == ""
    # The name can be used again, as a subagent that goes on does.
    again = worktrees.create(project, "s1-a1")
    assert read(again.execution_root, "app.py") == read(project, "app.py")


def test_a_project_inside_its_repository(project, tmp_path):
    write(project, "part/x.py", "x\n")
    worktrees = GitAgentWorktrees(project / "part", lambda: ("", "none"))
    made = worktrees.create(project / "part", "s1-a1")
    assert made.execution_root.name == "part"
    write(made.execution_root, "x.py", "y\n")

    worktrees.merge(made, project / "part", mark_conflicts=False)

    assert read(project, "part/x.py") == "y\n"


def test_a_folder_that_is_no_repository_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    (tmp_path / "plain").mkdir()
    with pytest.raises(WorktreeError, match="Git repository"):
        GitAgentWorktrees(tmp_path / "plain", lambda: ("", "none")).create(tmp_path / "plain", "s1-a1")


def test_the_index_it_works_with_keeps_the_time_of_the_real_one(project, worktrees):
    # Git reads files again that are as new as the index. With a newer index it takes a change that keeps the size,
    # made in the moment of the checkout, for none: the merge lost it about once in thirty times.
    root = worktrees.create(project, "s1-a1").execution_root
    own = Path(git(root, "rev-parse", "--path-format=absolute", "--git-path", "index"))
    os.utime(own, ns=(10**18, 10**18))
    with _index_like(root) as environment:
        assert Path(environment["GIT_INDEX_FILE"]).stat().st_mtime_ns == 10**18
