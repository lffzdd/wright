"""Shortcuts in the path checks of a search: the same answers, asked of the disk as often as before."""

import itertools
import os
from pathlib import Path

import pytest

from tests.runtime_helpers import posix_only
from wright.domain.gateway.runtime_types import ExecutionPath
from wright.domain.policy.permission.scope import is_under
from wright.domain.policy.permission.types import (
    GrantTarget,
    InvocationGrant,
    InvocationIdentity,
)
from wright.infrastructure.runtime import AuthorizedExecution, LocalExecutionBackend
from wright.infrastructure.runtime import local as local_module
from wright.infrastructure.runtime.authorized import _is_under

SPELLINGS = [
    "/", "//", "//a/b", "/a", "/a/", "/a/b", "/a//b", "/a/./b", "/a/../a/b", "/a/..", "/ab", "/ab/c", "/a/b/c", "/A/b",
    "a", "a/b", "", ".", "C:\\a", "C:\\a\\b", "c:/A/b", "\\\\host\\share\\a", "/a\\b", "/a/b ", "/a/é", "/a/é/x",
]


def test_containment_answers_what_the_policy_does():
    for path, root in itertools.product(SPELLINGS, repeat=2):
        try:
            expected = is_under(path, root)
        except ValueError:
            expected = False
        assert _is_under(ExecutionPath("local", path), ExecutionPath("local", root)) is expected, (path, root)
        assert not _is_under(ExecutionPath("other", path), ExecutionPath("local", root))


@posix_only
def test_local_paths_resolve_as_the_file_system_says(tmp_path):
    base = tmp_path.resolve()
    (base / "real/deep").mkdir(parents=True)
    (base / "real/deep/f").write_text("x")
    (base / "folder").symlink_to(base / "real")
    (base / "file").symlink_to(base / "real/deep/f")
    (base / "dangling").symlink_to(base / "nowhere")
    (base / "loop").symlink_to(base / "real/loop")
    backend = LocalExecutionBackend(base, lambda: base)
    spellings = [
        "real/deep/f", "folder/deep/f", "file", "dangling", "dangling/x", "missing/x", "real/deep/f/x", "real/../folder",
        "real//deep", "real/./deep", "folder/../real",
    ]
    for spelling in spellings:
        path = f"{base}/{spelling}"
        assert backend.revalidate_path(ExecutionPath("local", path)).value == str(Path(path).resolve()), spelling
    plain, linked = (ExecutionPath("local", f"{base}/{name}") for name in ("real/deep", "folder/deep"))
    assert backend.paths_unchanged((plain,)) and backend.paths_unchanged((plain, ExecutionPath("local", f"{base}/no")))
    assert not backend.paths_unchanged((plain, linked))
    assert not backend.paths_unchanged((ExecutionPath("other", plain.value),))


@pytest.fixture
def searching(tmp_path):
    base = tmp_path.resolve()
    project, protected = base / "project", base / "home/protected"
    project.mkdir()
    protected.mkdir(parents=True)
    for number in range(5):
        (project / f"{number}.txt").write_text("needle\n")
    (project / "secret").mkdir()
    (project / "secret/s.txt").write_text("needle\n")
    backend = LocalExecutionBackend(project, lambda: project)
    root = backend.resolve_path(".")
    checks = []
    grant = InvocationGrant(
        identity=InvocationIdentity("session", call_id="call"), environment_id="local", cwd=root, operations=frozenset({"file_read"}),
        targets=(GrantTarget(root, "file_read", recursive=True),),
        blocked_paths=tuple(backend.resolve_path(str(path)) for path in (protected, project / "secret")),
    )
    return AuthorizedExecution(backend, grant, validator=lambda: checks.append(1)), root, protected, checks


def test_a_glob_checks_the_policy_and_the_protected_folders_for_every_file(searching, monkeypatch):
    execution, root, _, checks = searching
    looks = []
    unchanged = LocalExecutionBackend.paths_unchanged
    monkeypatch.setattr(
        LocalExecutionBackend, "paths_unchanged", lambda self, paths: looks.append(1) or unchanged(self, paths),
    )
    found = [Path(entry.path.value).name for entry in execution.glob(root, "**/*.txt")]
    assert sorted(found) == [f"{number}.txt" for number in range(5)]
    # Once for the directory, once for each of the six files, the protected one included.
    assert len(checks) == len(looks) == 7


@posix_only
def test_a_protected_folder_moved_during_a_glob_ends_the_results(searching):
    execution, root, protected, _ = searching
    entries = iter(execution.glob(root, "*.txt"))
    next(entries)
    protected.rename(protected.with_name("moved"))
    os.symlink(protected.with_name("moved"), protected)
    assert list(entries) == []


@posix_only
def test_the_disk_is_asked_again_each_time(tmp_path, monkeypatch):
    asked = []
    lstat = os.lstat
    monkeypatch.setattr(local_module.os, "lstat", lambda path: asked.append(path) or lstat(path))
    base = tmp_path.resolve()
    backend = LocalExecutionBackend(base, lambda: base)
    paths = tuple(ExecutionPath("local", f"{base}/{name}") for name in ("a", "b", "c"))
    asked.clear()
    assert backend.paths_unchanged(paths)
    first = list(asked)
    assert len(first) == len(set(first))  # a folder they share is looked at once
    assert {path.value for path in paths} < set(first)
    asked.clear()
    assert backend.paths_unchanged(paths)
    assert asked == first
