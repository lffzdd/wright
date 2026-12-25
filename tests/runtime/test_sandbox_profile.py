"""Paths the native sandboxes keep read-only inside writable roots."""

import subprocess
from pathlib import Path
from types import SimpleNamespace

from wright.domain.gateway.execution import ExecutionPath
from wright.infrastructure.runtime.sandbox_profile import (
    git_control_paths,
    profile_paths,
    runtime_roots,
)


def _gitdir(path):
    (path / "hooks").mkdir(parents=True)
    (path / "HEAD").write_text("ref: refs/heads/main\n")
    (path / "config").write_text("[core]\n")
    return path


def _grant(root):
    path = ExecutionPath("local", str(root))
    return SimpleNamespace(shell_readable=(path,), shell_writable=(path,), targets=(), origin="", cwd=path)


def test_git_control_paths_cover_submodule_gitdirs(tmp_path):
    main = _gitdir(tmp_path / ".git")
    plain = _gitdir(main / "modules" / "sub")
    slashed = _gitdir(main / "modules" / "lib" / "sub")
    nested = _gitdir(plain / "modules" / "inner")

    paths = set(git_control_paths(_grant(tmp_path)))

    for gitdir in (main, plain, slashed, nested):
        assert {gitdir / "config", gitdir / "config.worktree", gitdir / "hooks"} <= paths, gitdir


def test_git_control_paths_ignore_directories_that_are_not_gitdirs(tmp_path):
    main = _gitdir(tmp_path / ".git")
    (main / "modules" / "partial").mkdir(parents=True)

    assert not any("partial" in str(path) for path in git_control_paths(_grant(tmp_path)))


def test_installed_interpreters_are_readable_but_not_what_lies_beside_them(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    pythons = tmp_path / ".local" / "share" / "uv" / "python"
    pythons.mkdir(parents=True)
    (pythons.parent / "credentials").mkdir()
    (tmp_path / "work").mkdir()
    (tmp_path / ".pyenv").mkdir()
    (tmp_path / ".pyenv" / "versions").symlink_to(tmp_path / "work", target_is_directory=True)

    assert [root for root in runtime_roots() if root.is_relative_to(tmp_path)] == [pythons]


def _git(folder, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=folder, check=True, capture_output=True)


def _repository(folder):
    folder.mkdir()
    _git(folder, "init", "-q")
    _git(folder, "commit", "-q", "--allow-empty", "-m", "base")
    return folder


def _writable(root):
    return profile_paths(_grant(root))[1]


def test_a_linked_worktree_may_write_to_its_repository(tmp_path):
    repository = _repository(tmp_path / "repo")
    tree = tmp_path / "tree"
    _git(repository, "worktree", "add", "-q", str(tree))
    common = repository / ".git"

    assert _writable(tree) == [tree, common]
    controls = set(git_control_paths(_grant(tree)))
    own = common / "worktrees" / "tree"
    assert {tree / ".git", common / "config", common / "hooks", own / "commondir", own / "gitdir", own / "config.worktree"} <= controls


def test_a_git_file_that_names_somebody_elses_repository_opens_nothing(tmp_path):
    repository = _repository(tmp_path / "repo")
    _git(repository, "worktree", "add", "-q", str(tmp_path / "tree"))
    fake = tmp_path / "fake"
    fake.mkdir()
    for target in (repository / ".git", repository / ".git" / "worktrees" / "tree"):
        (fake / ".git").write_text(f"gitdir: {target}\n")
        assert _writable(fake) == [fake]


def test_a_project_inside_a_repository_and_a_submodule_can_commit(tmp_path):
    repository = _repository(tmp_path / "repo")
    package = repository / "packages" / "web"
    package.mkdir(parents=True)
    assert _writable(package) == [package, repository / ".git"]

    library = _repository(tmp_path / "lib")
    _git(repository, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(library), "sub")
    assert _writable(repository / "sub") == [repository / "sub", repository / ".git" / "modules" / "sub"]


def test_a_home_folder_under_version_control_stays_closed(tmp_path, monkeypatch):
    home = _repository(tmp_path / "home")
    monkeypatch.setattr(Path, "home", lambda: home)
    (home / "work").mkdir()
    assert _writable(home / "work") == [home / "work"]
