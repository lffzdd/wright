import subprocess

import pytest

from tests.runtime_helpers import posix_only
from wright.application.workspace.changes import list_changes
from wright.application.workspace.git_status import summarize_git
from wright.domain.model.workspace.project import ProjectContext


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init")
    git(root, "config", "user.email", "qa@example.test")
    git(root, "config", "user.name", "QA")
    (root / "tracked.txt").write_text("base\n")
    git(root, "add", ".")
    git(root, "commit", "-m", "base")
    return root


@posix_only
def test_summary_counts_individual_new_files_and_a_rename_once(tmp_path):
    root = repo(tmp_path)
    git(root, "mv", "tracked.txt", "renamed.txt")
    folder = root / "new"
    folder.mkdir()
    (folder / "one.txt").write_text("one\n")
    (folder / "two\nlines.txt").write_text("two\n")
    assert summarize_git(root)["uncommitted_count"] == 3


def test_summary_of_subdirectory_excludes_other_workspace_changes(tmp_path):
    root = repo(tmp_path)
    (root / "tracked.txt").write_text("outside edit\n")
    folder = root / "sub"
    folder.mkdir()
    (folder / "inside.txt").write_text("inside edit\n")
    assert summarize_git(folder)["uncommitted_count"] == 1


@posix_only
def test_summary_counts_the_same_files_as_the_changes_view(tmp_path):
    root = repo(tmp_path)
    for name in ("staged.txt", "both.txt", "gone.txt"):
        (root / name).write_text("x\n")
    git(root, "add", ".")
    git(root, "commit", "-m", "more")
    (root / "tracked.txt").write_text("edited\n")
    (root / "staged.txt").write_text("edited\n")
    (root / "both.txt").write_text("one\n")
    git(root, "add", "staged.txt", "both.txt")
    (root / "both.txt").write_text("two\n")
    (root / "gone.txt").unlink()
    (root / "new.txt").write_text("new\n")
    context = ProjectContext.local(root)
    listed = {row["path"] for scope in ("staged", "unstaged") for row in list_changes(context, scope)["changes"]}
    assert summarize_git(root)["uncommitted_count"] == len(listed) == 5


@pytest.mark.parametrize("failure", [
    subprocess.TimeoutExpired("git", 1), subprocess.CalledProcessError(128, "git"), OSError("no git"),
])
def test_a_git_that_does_not_answer_is_unknown_not_clean(tmp_path, monkeypatch, failure):
    root = repo(tmp_path)

    def fail(*_args, **_kwargs):
        raise failure

    monkeypatch.setattr("wright.application.workspace.git_status._git", fail)
    summary = summarize_git(root)
    assert summary["git"] is True and summary["branch"]
    assert summary["uncommitted_count"] is None and summary["dirty"] is None


def test_a_plain_folder_has_no_count(tmp_path):
    assert summarize_git(tmp_path) == {"git": False, "branch": None, "uncommitted_count": None, "dirty": None}


def test_reading_status_never_takes_the_index_lock(tmp_path, monkeypatch):
    root = repo(tmp_path)
    seen = []
    real = subprocess.run

    def run(command, **options):
        if "status" in command:
            seen.append((options["env"]["GIT_OPTIONAL_LOCKS"], options["timeout"]))
        return real(command, **options)

    monkeypatch.setattr("wright.application.workspace.git_status.subprocess.run", run)
    assert summarize_git(root)["uncommitted_count"] == 0
    assert seen == [("0", 10.0)]
