"""Reading what a push would send, from real repositories."""

from __future__ import annotations

import subprocess
import sys

import pytest

from wright.domain.model.memory import Push
from wright.infrastructure.publishing.unpushed import read_unpushed


def git(folder, *args):
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   check=True, capture_output=True)


def commit(folder, name, text, message):
    (folder / name).write_text(text, encoding="utf-8")
    git(folder, "add", "-A")
    git(folder, "commit", "-qm", message)


@pytest.fixture
def repo(tmp_path):
    remote, work = tmp_path / "remote.git", tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    git(work, "remote", "add", "origin", str(remote))
    commit(work, "old.py", "published = 1\n", "Published")
    git(work, "push", "-q", "-u", "origin", "main")
    return work


def test_only_what_no_remote_has_is_read(repo):
    commit(repo, "old.py", "changed = 2\n", "改动说明")
    found = read_unpushed(repo, Push())
    assert "改动说明" in found.messages and "Published" not in found.messages
    assert "changed = 2" in found.files and "old.py" in found.files
    assert "published = 1" not in found.files  # a removed line is not sent


def test_nothing_new_is_nothing_to_check(repo):
    found = read_unpushed(repo, Push())
    assert not found.messages.strip() and not found.files.strip()


def test_another_branch_is_read_when_it_is_the_one_pushed(repo):
    git(repo, "switch", "-qc", "other")
    commit(repo, "b.py", "other = 1\n", "Other")
    git(repo, "switch", "-q", "main")
    assert "other = 1" not in read_unpushed(repo, Push()).files
    assert "other = 1" in read_unpushed(repo, Push(revisions=("other",))).files
    assert "other = 1" in read_unpushed(repo, Push(revisions=("--branches",))).files


def test_what_only_the_merge_commit_adds_is_read(repo):
    git(repo, "switch", "-qc", "other")
    commit(repo, "old.py", "theirs = 1\n", "Other")
    git(repo, "push", "-q", "origin", "other")
    git(repo, "switch", "-q", "main")
    commit(repo, "old.py", "ours = 1\n", "Main")
    git(repo, "merge", "-q", "-s", "ours", "--no-commit", "other")
    (repo / "old.py").write_text("ours = 1\ntheirs = 1\nresolved = 1\n", encoding="utf-8")
    (repo / "extra.py").write_text("extra = 1\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "Merge")
    found = read_unpushed(repo, Push()).files
    assert "resolved = 1" in found and "extra = 1" in found and "extra.py" in found
    assert "theirs = 1" not in found  # published with the other branch


@pytest.mark.parametrize("committed", [True, False])
def test_file_names_are_read_as_they_are(repo, committed):
    # Git quotes a tab even where it leaves other letters alone; Windows allows none in a name.
    name = "给小美的游戏.py" if sys.platform == "win32" else "给小美的\t游戏.py"
    git(repo, "mv", "old.py", name)
    if committed:
        git(repo, "commit", "-qm", "Rename")
    found = read_unpushed(repo, Push(uncommitted=not committed)).files
    assert name in found and "old.py" not in found


def test_an_added_line_that_looks_like_a_header_is_read(repo):
    commit(repo, "a.sql", "++ b/secret-name\n", "Add")
    assert "++ b/secret-name" in read_unpushed(repo, Push()).files


def test_files_that_the_same_command_commits_are_read(repo):
    (repo / "old.py").write_text("edited = 3\n", encoding="utf-8")
    (repo / "new.py").write_text("名字 = 4\n", encoding="utf-8")
    assert "edited" not in read_unpushed(repo, Push()).files
    found = read_unpushed(repo, Push(uncommitted=True)).files
    assert "edited = 3" in found and "名字 = 4" in found and "new.py" in found


def test_a_first_commit_without_a_remote_is_read(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "a.py").write_text("first = 1\n", encoding="utf-8")
    assert "first = 1" in read_unpushed(tmp_path, Push(uncommitted=True)).files
    commit(tmp_path, "a.py", "first = 1\n", "First")
    assert "first = 1" in read_unpushed(tmp_path, Push()).files


def test_a_folder_without_a_repository_is_an_error(tmp_path):
    with pytest.raises(OSError):
        read_unpushed(tmp_path / "missing", Push())
