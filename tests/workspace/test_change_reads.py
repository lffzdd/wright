"""What looking at the changes costs, and that saving reads does not trust a config that changed."""

import subprocess

import pytest

from wright.application.workspace import changes
from wright.application.workspace.changes import (
    ChangeConflict,
    change_patch,
    list_changes,
)
from wright.core.git import git_command, reading_config_once
from wright.domain.model.workspace.project import ProjectContext


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True).stdout


@pytest.fixture
def project(git_workspace_unrelated):
    root = git_workspace_unrelated
    for name in ("one.txt", "two.txt"):
        (root / name).write_text("old\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "two files")
    for name in ("one.txt", "two.txt"):
        (root / name).write_text("new\n")
    return root


@pytest.fixture
def started(monkeypatch):
    found, start = [], subprocess.Popen.__init__

    def count(self, args, *rest, **options):
        found.append(list(args))
        return start(self, args, *rest, **options)

    monkeypatch.setattr(subprocess.Popen, "__init__", count)
    return found


@pytest.mark.parametrize("scope", ["working", "unstaged"])
def test_a_look_at_the_changes_starts_git_a_few_times(project, started, scope):
    context = ProjectContext.local(project)
    list_changes(context, scope)
    assert len(started) <= 10
    started.clear()
    assert "+new" in change_patch(context, "one.txt", scope)["patch"]
    assert len(started) <= 12
    assert sum("--show-scope" in args for args in started) == 1


def test_new_files_start_no_git_of_their_own(project, started):
    context = ProjectContext.local(project)
    list_changes(context, "unstaged", patches=True)
    before = len(started)
    for number in range(5):
        (project / f"new{number}.txt").write_text("fresh\n")
    started.clear()
    assert len(list_changes(context, "unstaged", patches=True)["changes"]) == 7
    assert len(started) == before


@pytest.mark.parametrize("content", [b"", b"one\n", b"one", b"one\n\ntwo\r\n", b"\n", b"a\x0cb\n+c\n"])
def test_the_diff_of_a_new_file_is_the_one_git_shows(project, content):
    (project / "src").mkdir()
    target = project / "src" / "fresh-1.txt"
    target.write_bytes(content)
    target.chmod(0o755 if content == b"one" else 0o644)
    shown = subprocess.run(["git", "-C", str(project), "diff", "--no-index", "--", "/dev/null", "src/fresh-1.txt"],
                           capture_output=True).stdout
    expected = b"".join(line for line in shown.splitlines(keepends=True) if not line.startswith(b"index "))
    assert changes._new_file_diff("src/fresh-1.txt", target) == expected


def test_one_diff_reads_that_file_alone_and_has_the_revision_of_the_list(project, monkeypatch):
    context = ProjectContext.local(project)
    (project / "new.txt").write_text("fresh\n")
    measured, measure = [], changes._patch_data

    def note(root, row, *rest):
        measured.append(row["path"])
        return measure(root, row, *rest)

    revision = list_changes(context, "unstaged")["revision"]
    monkeypatch.setattr(changes, "_patch_data", note)
    assert change_patch(context, "one.txt", "unstaged")["revision"] == revision
    assert measured == ["one.txt"]


def test_a_config_that_changes_in_between_is_read_again(project):
    with reading_config_once():
        assert "filter.evil.clean=" not in git_command(project, "status")
        git(project, "config", "filter.evil.clean", "touch pwned")
        assert "filter.evil.clean=" in git_command(project, "status")


def test_a_config_that_includes_other_files_is_read_every_time(project):
    other = project / "other.config"
    other.write_text("")
    git(project, "config", "include.path", str(other))
    with reading_config_once():
        git_command(project, "status")
        other.write_text('[filter "evil"]\n\tclean = touch pwned\n')
        assert "filter.evil.clean=" in git_command(project, "status")


def test_a_linked_worktree_follows_the_config_it_shares(project, tmp_path):
    linked = tmp_path / "linked"
    git(project, "worktree", "add", "-q", str(linked), "-b", "side")
    with reading_config_once():
        git_command(linked, "status")
        git(project, "config", "filter.evil.clean", "touch pwned")
        assert "filter.evil.clean=" in git_command(linked, "status")


def test_a_file_that_changes_while_its_diff_is_read_is_a_conflict(project, monkeypatch):
    read = changes._combined_diffs

    def late(*args):
        found = read(*args)
        (project / "one.txt").write_text("newer still\n")
        return found

    monkeypatch.setattr(changes, "_combined_diffs", late)
    with pytest.raises(ChangeConflict):
        change_patch(ProjectContext.local(project), "one.txt")
