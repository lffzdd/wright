"""A copy of a project that is thrown away: what it has, and that nothing done in it reaches the original."""

from __future__ import annotations

import os
import subprocess

import pytest

from wright.core.paths import project_copies_dir
from wright.domain.model.workspace.copy import ProjectCopyError
from wright.infrastructure.workspace import project_copies
from wright.infrastructure.workspace.project_copies import ProjectCopies

pytestmark = pytest.mark.skipif(os.name != "posix", reason="copies are made on macOS and Linux only")


def git(root, *args):
    identity = ("-c", "user.name=T", "-c", "user.email=t@localhost", "-c", "commit.gpgsign=false")
    return subprocess.run(["git", *identity, *args], cwd=root, check=True, capture_output=True, text=True).stdout


def everything(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "state"))
    root = tmp_path / "shop"
    root.mkdir()
    return root


@pytest.fixture
def repository(project):
    git(project, "init", "-q", "-b", "main")
    (project / ".gitignore").write_text("node_modules/\n*.log\n")
    (project / "a.py").write_text("one\n")
    (project / "gone.py").write_text("x\n")
    git(project, "add", ".")
    git(project, "commit", "-qm", "first")
    git(project, "branch", "other")
    git(project, "remote", "add", "origin", "https://user:secret@example.com/shop.git")
    git(project, "update-ref", "refs/remotes/origin/main", "HEAD")
    (project / "a.py").write_text("one\ntwo\n")
    git(project, "add", "a.py")
    (project / "a.py").write_text("one\ntwo\nthree\n")
    (project / "gone.py").unlink()
    (project / "new.py").write_text("new\n")
    (project / "noise.log").write_text("ignored\n")
    return project


def test_a_copy_shows_the_same_state_of_work_as_the_project(repository):
    copy = ProjectCopies(repository).create("s1").execution_root
    for command in (("status", "--porcelain"), ("diff",), ("diff", "--cached"), ("log", "--format=%H %s"),
                    ("branch", "--list", "-a", "--format=%(refname)")):
        assert git(copy, *command) == git(repository, *command), command
    assert copy.name == "shop" and not (copy / "noise.log").exists()
    assert git(copy, "remote") == "" and "secret" not in (copy / ".git" / "config").read_text()


def test_nothing_done_in_a_copy_reaches_the_project(repository):
    before = everything(repository)
    copies = ProjectCopies(repository)
    context = copies.create("s1")
    copy = context.execution_root
    (copy / "a.py").write_text("one\ntwo\nfour\n")
    (copy / "sub").mkdir()
    (copy / "sub" / "b c.py").write_text("b\n")
    git(copy, "add", ".")
    git(copy, "commit", "-qm", "in the copy")
    git(copy, "branch", "-D", "other")
    (copy / "new.py").unlink()
    changes = {item["path"]: item for item in copies.changes(context)}
    assert set(changes) == {"a.py", "sub/b c.py", "new.py"}
    assert (changes["a.py"]["additions"], changes["a.py"]["deletions"]) == (1, 1)
    assert "-three" in changes["a.py"]["patch"] and "+four" in changes["a.py"]["patch"]
    copies.remove("s1")
    assert everything(repository) == before
    assert not list(project_copies_dir(repository).iterdir())


def test_attributes_and_settings_written_in_a_copy_run_nothing(repository, tmp_path):
    copies = ProjectCopies(repository)
    context = copies.create("s1")
    copy = context.execution_root
    ran = tmp_path / "ran"
    (copy / ".gitattributes").write_text("*.py filter=evil diff=evil\n")
    for key in ("filter.evil.clean", "diff.evil.textconv", "core.fsmonitor"):
        git(copy, "config", key, f"touch {ran}; cat")
    (copy / "a.py").write_text("changed\n")
    ran.unlink(missing_ok=True)
    assert "a.py" in {item["path"] for item in copies.changes(context)}
    assert not ran.exists()


def test_a_folder_of_a_repository_comes_with_the_repository(repository):
    (repository / "web").mkdir()
    (repository / "web" / "x.js").write_text("x\n")
    copies = ProjectCopies(repository / "web")
    context = copies.create("s1")
    assert context.execution_root.name == "web" and (context.execution_root.parent / "a.py").is_file()
    (context.execution_root / "x.js").write_text("y\n")
    assert [item["path"] for item in copies.changes(context)] == ["web/x.js"]


def test_a_folder_without_git_and_a_repository_without_commits_are_copied(project):
    (project / "note.md").write_text("a\n")
    copies = ProjectCopies(project)
    context = copies.create("s1")
    assert not (context.execution_root / ".git").exists()
    (context.execution_root / "note.md").write_text("b\n")
    assert [item["path"] for item in copies.changes(context)] == ["note.md"]
    git(project, "init", "-q")
    assert (copies.create("s2").execution_root / "note.md").is_file()


def test_installed_packages_are_read_where_they_are_unless_they_lead_back_to_the_project(repository):
    packages = repository / "node_modules"
    (packages / "left").mkdir(parents=True)
    (repository / "package.json").write_text("{}")
    copies = ProjectCopies(repository)
    context = copies.create("s1")
    link = context.execution_root / "node_modules"
    assert link.is_symlink() and (link / "left").is_dir()
    assert "node_modules" not in git(context.execution_root, "status", "--porcelain")
    assert copies.changes(context) == []
    copies.remove("s1")
    assert (packages / "left").is_dir()
    (packages / "own").symlink_to(repository)
    assert not (copies.create("s2").execution_root / "node_modules").exists()


def test_a_project_that_is_too_large_leaves_nothing_behind(repository, monkeypatch):
    monkeypatch.setattr(project_copies, "MAX_FILES", 2)
    with pytest.raises(ProjectCopyError) as refused:
        ProjectCopies(repository).create("s1")
    assert refused.value.reason == "large" and not list(project_copies_dir(repository).iterdir())
