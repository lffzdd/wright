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
from wright.infrastructure.runtime import authorized as authorized_module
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


class _Revoked(Exception):
    pass


def _during_the_search(monkeypatch, happen, after=3):
    """Something happens once the backend has already handed over some paths."""
    find = LocalExecutionBackend.find_paths

    def paths(self, *args, **kwargs):
        for number, path in enumerate(find(self, *args, **kwargs)):
            if number == after:
                happen()
            yield path
        if after is None:
            happen()

    monkeypatch.setattr(LocalExecutionBackend, "find_paths", paths)


def test_a_glob_never_gives_a_protected_or_ungranted_path(searching, tmp_path):
    execution, root, protected, _ = searching
    (protected / "p.txt").write_text("x")
    if os.name != "nt":
        (Path(root.value) / "out").symlink_to(protected)
        (Path(root.value) / "in.txt").symlink_to(Path(root.value) / "secret/s.txt")
    found = [Path(entry.path.value).name for entry in execution.glob(root, "**/*.txt").entries]
    assert sorted(found) == [f"{number}.txt" for number in range(5)]
    assert [entry.path for entry in execution.glob(root, "secret/*").entries] == []
    assert [entry.path for entry in execution.glob(root, "out/*").entries] == []


@pytest.mark.parametrize("after", [0, 3, None])
@pytest.mark.parametrize("recheck", [0, 60])
def test_a_policy_change_during_a_glob_leaves_no_result(searching, monkeypatch, after, recheck):
    # However rarely the policy is looked at on the way, it is after the last path was found.
    execution, root, _, _ = searching
    monkeypatch.setattr(authorized_module, "_SEARCH_RECHECK_SECONDS", recheck)

    def revoke():
        def refuse():
            raise _Revoked
        execution._validator = refuse

    _during_the_search(monkeypatch, revoke, after)
    with pytest.raises(_Revoked):
        execution.glob(root, "*.txt")


@pytest.mark.parametrize("after", [0, 3, None])
def test_an_execution_closed_during_a_glob_gives_no_result(searching, monkeypatch, after):
    execution, root, _, _ = searching
    _during_the_search(monkeypatch, execution.close, after)
    with pytest.raises(PermissionError):
        execution.glob(root, "*.txt")


@posix_only
@pytest.mark.parametrize("after", [0, 3, None])
@pytest.mark.parametrize("recheck", [0, 60])
def test_a_protected_folder_moved_during_a_glob_leaves_no_result(searching, monkeypatch, after, recheck):
    execution, root, protected, _ = searching
    monkeypatch.setattr(authorized_module, "_SEARCH_RECHECK_SECONDS", recheck)

    def move():
        protected.rename(protected.with_name("moved"))
        os.symlink(protected.with_name("moved"), protected)

    _during_the_search(monkeypatch, move, after)
    with pytest.raises(PermissionError):
        execution.glob(root, "*.txt")


def test_a_glob_out_of_time_is_checked_like_a_finished_one(searching, monkeypatch):
    execution, root, _, _ = searching

    def late():
        execution.close()
        raise TimeoutError

    _during_the_search(monkeypatch, late)
    with pytest.raises(PermissionError):
        execution.glob(root, "*.txt")


def test_the_policy_is_not_read_again_for_every_path_of_a_glob(searching):
    execution, root, _, checks = searching
    assert len(execution.glob(root, "**/*.txt").entries) == 5
    assert len(checks) <= 3


@posix_only
def test_a_result_that_became_a_link_is_not_named(searching):
    execution, root, protected, _ = searching
    first, second = [entry.path for entry in execution.glob(root, "*.txt").entries][:2]
    (protected / "target.txt").write_text("x")
    Path(first.value).unlink()
    Path(first.value).symlink_to(protected / "target.txt")
    assert execution.display_paths([first, second, first]) == [None, Path(second.value).name, None]


def test_names_are_not_given_after_a_policy_change(searching):
    execution, root, _, _ = searching
    paths = [entry.path for entry in execution.glob(root, "*.txt").entries]

    def refuse():
        raise _Revoked
    execution._validator = refuse
    with pytest.raises(_Revoked):
        execution.display_paths(paths)


@posix_only
def test_a_group_of_paths_is_looked_at_as_each_of_them_is(tmp_path):
    base = tmp_path.resolve()
    (base / "real/deep").mkdir(parents=True)
    (base / "real/deep/f").write_text("xy")
    (base / "folder").symlink_to(base / "real")
    (base / "file").symlink_to(base / "real/deep/f")
    (base / "dangling").symlink_to(base / "nowhere")
    backend = LocalExecutionBackend(base, lambda: base)
    paths = [ExecutionPath("local", f"{base}/{name}") for name in (
        "real/deep/f", "real/deep", "folder/deep/f", "file", "dangling", "missing", "missing/x", "real/deep/f/x",
        "real/../folder", "real//deep", "real/./deep", "real/deep/f",
    )] + [ExecutionPath("local", "/")]
    for path, entry in zip(paths, backend.look_at(paths), strict=True):
        current = backend.revalidate_path(path)
        assert entry.path == current, path
        if not path.value.endswith("deep/f/x"):  # below a file: metadata raises, a group must go on
            assert entry.metadata == backend.metadata(current), path


@posix_only
def test_the_disk_is_asked_again_each_time(tmp_path, monkeypatch):
    asked = []
    stored = local_module.stored
    monkeypatch.setattr(local_module, "stored", lambda path: asked.append(path) or stored(path))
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
