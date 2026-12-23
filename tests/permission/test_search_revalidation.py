"""A search checks every file, and the policy often enough that a change stops it."""

from pathlib import Path

import pytest

from wright.application.permission.service import PermissionConflict, PermissionService
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolCall
from wright.domain.policy.permission.types import PermissionSubject
from wright.infrastructure.config.permission_store import FilePermissionRepository
from wright.infrastructure.runtime import AuthorizedExecution, LocalExecutionBackend
from wright.infrastructure.runtime import authorized as authorized_module
from wright.infrastructure.tools.file.search import grep_tool

pytestmark = pytest.mark.usefixtures("asks_first")

FILES = 300


@pytest.fixture
def opened(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    for number in range(FILES):
        (project / f"{number}.txt").write_text("needle\n")
    session = Session.create("search", project)
    service = PermissionService(FilePermissionRepository(project), execution_factory=AuthorizedExecution)
    subject = PermissionSubject(grep_tool.name, False, grep_tool.access_descriptor, lambda _: None)

    def open_execution(backend=None):
        return service.authorize(
            session, ToolCall(grep_tool.name, {"pattern": "needle"}, "c"), subject,
            backend=backend or LocalExecutionBackend(project, lambda: project), requires_execution=True,
        ).execution

    return session, service, open_execution


def _count_checks(execution):
    calls = []
    validate = execution._validator
    execution._validator = lambda: (calls.append(1), validate())
    return calls


def test_the_policy_is_not_read_again_for_every_file(opened, monkeypatch):
    _, _, open_execution = opened
    execution = open_execution()
    root = execution.resolve_path(".")
    calls = _count_checks(execution)
    monkeypatch.setattr(authorized_module, "_SEARCH_RECHECK_SECONDS", 60)
    found = list(execution.search_files(execution.iter_search_candidates(root), "nothing like this"))
    assert found == []
    assert len(calls) <= 4


def test_a_policy_change_stops_a_search_that_is_going_on(opened, monkeypatch):
    session, service, open_execution = opened
    execution = open_execution()
    monkeypatch.setattr(authorized_module, "_SEARCH_RECHECK_SECONDS", 0)
    candidates = iter(execution.iter_search_candidates(execution.resolve_path(".")))
    next(candidates)
    service.set_modes(session, permission_mode="acceptEdits")
    with pytest.raises(PermissionConflict):
        next(candidates)


def test_a_match_is_not_returned_after_a_policy_change(opened, monkeypatch):
    session, service, open_execution = opened
    execution = open_execution()
    # However rarely the files are checked, each match is.
    monkeypatch.setattr(authorized_module, "_SEARCH_RECHECK_SECONDS", 60)
    matches = iter(execution.search_files(execution.iter_search_candidates(execution.resolve_path(".")), "needle"))
    next(matches)
    service.set_modes(session, permission_mode="acceptEdits")
    with pytest.raises(PermissionConflict):
        next(matches)


def test_a_closed_execution_gives_no_more_files(opened, monkeypatch):
    _, _, open_execution = opened
    execution = open_execution()
    monkeypatch.setattr(authorized_module, "_SEARCH_RECHECK_SECONDS", 60)
    candidates = iter(execution.iter_search_candidates(execution.resolve_path(".")))
    next(candidates)
    execution.close()
    assert list(candidates) == []


def test_a_protected_file_is_never_searched(opened, tmp_path, monkeypatch):
    _, _, open_execution = opened
    monkeypatch.setattr(authorized_module, "_SEARCH_RECHECK_SECONDS", 60)
    project = tmp_path / "project"
    monkeypatch.setenv("WRIGHT_HOME", str(project / "home"))
    execution = open_execution()
    protected = next(path for path in execution.grant.blocked_paths
                     if Path(path.value).is_relative_to(project) and not path.value.endswith(".json"))
    if not Path(protected.value).exists():
        Path(protected.value).parent.mkdir(parents=True, exist_ok=True)
        Path(protected.value).write_text("needle")
    inside = protected
    if Path(protected.value).is_dir():
        Path(protected.value, "a.txt").write_text("needle")
        inside = execution._backend.resolve_path(f"{protected.value}/a.txt")
    allowed = execution.resolve_path("1.txt")
    assert [match.path for match in execution.search_files([allowed, inside], "needle")] == [allowed]
