"""Another spelling of a name that the file system takes for the same file is the same file for permissions too."""

import os
import sys
from pathlib import Path

import pytest

from wright.core.true_paths import resolved, true_path
from wright.domain.gateway.runtime_types import ExecutionPath
from wright.domain.policy.permission.types import (
    GrantTarget,
    InvocationGrant,
    InvocationIdentity,
)
from wright.infrastructure.runtime import AuthorizedExecution, LocalExecutionBackend


@pytest.fixture
def folder(tmp_path):
    base = tmp_path.resolve()
    (base / "Probe").mkdir()
    if not (base / "PROBE").exists():
        pytest.skip("this file system tells such names apart")
    return base


@pytest.fixture
def execution(folder):
    project = folder / "Project"
    (project / "secret").mkdir(parents=True)
    (project / "secret/s.txt").write_text("needle\n")
    (project / "caf\u00e9").mkdir()
    (project / "caf\u00e9/s.txt").write_text("needle\n")
    backend = LocalExecutionBackend(project, lambda: project)
    root = backend.resolve_path(".")
    grant = InvocationGrant(
        identity=InvocationIdentity("session", call_id="call"), environment_id="local", cwd=root,
        operations=frozenset({"file_read", "file_write"}),
        targets=(GrantTarget(root, "file_read", recursive=True), GrantTarget(root, "file_write", recursive=True)),
        blocked_paths=(
            backend.resolve_path("secret"), backend.resolve_path("caf\u00e9"), backend.resolve_path("later/settings.json"),
        ),
    )
    return AuthorizedExecution(backend, grant)


@pytest.mark.parametrize("name", ["secret/s.txt", "SECRET/s.txt", "Secret/S.TXT", "cafe\u0301/s.txt", "CAF\u00c9/s.txt"])
def test_a_protected_file_is_protected_in_every_spelling(execution, name):
    path = ExecutionPath("local", f"{execution.grant.cwd.value}/{name}")
    if not os.path.exists(path.value):
        pytest.skip("another file here: Windows ignores case, but keeps the two forms of an accented letter apart")
    for use in (
        lambda: execution.read_text(path, encoding="utf-8"),
        lambda: execution.write_text(path, "x", encoding="utf-8"),
        lambda: execution.resolve_path(name),
        lambda: list(execution.iter_search_candidates(ExecutionPath("local", os.path.dirname(path.value)))),
    ):
        with pytest.raises(PermissionError):
            use()
    root, pattern = execution.grant.cwd, f"{name.partition('/')[0]}/*"
    assert execution.glob(root, pattern).entries == ()
    assert execution.display_paths([path]) == [None]


@pytest.mark.parametrize("name", ["later/settings.json", "later/Settings.JSON", "LATER/settings.json"])
def test_a_protected_file_that_does_not_exist_yet_cannot_be_made_in_another_spelling(execution, name):
    with pytest.raises(PermissionError):
        execution.write_text(ExecutionPath("local", f"{execution.grant.cwd.value}/{name}"), "x", encoding="utf-8")


def test_the_stored_spelling_is_given(folder):
    (folder / "Probe/File.txt").write_text("x")
    assert resolved(folder / "PROBE/file.TXT") == folder / "Probe/File.txt"
    assert true_path(folder / "pRoBe/New/Name") == folder / "Probe/New/Name"
    assert true_path(Path("/")) == Path("/")


def test_a_hard_link_keeps_the_name_it_was_asked_by(folder):
    (folder / "one").mkdir()
    (folder / "one/a.txt").write_text("x")
    os.link(folder / "one/a.txt", folder / "Probe/A.txt")
    os.link(folder / "one/a.txt", folder / "Probe/other")
    for name in ("one/a.txt", "Probe/A.txt", "Probe/other", "one/a.txt"):
        os.stat(folder / name)
        assert true_path(folder / name) == folder / name
    assert true_path(folder / "PROBE/OTHER") == folder / "Probe/other"


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS volumes")
def test_the_root_of_a_volume_keeps_its_folder_name():
    for path in ("/System/Volumes/Data", "/private/var", "/Users"):
        assert true_path(Path(path)) == Path(path)
