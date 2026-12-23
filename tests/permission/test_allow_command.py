"""``/allow``: the user opens a file or folder by name, credentials included."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_session_switching import directory as directory_fixture
from tests.test_session_switching import model as model_fixture
from wright.application.session.controls import apply_control, interpret_control
from wright.application.session_runtime.errors import SessionServiceError
from wright.core.true_paths import resolved
from wright.domain.gateway.runtime_types import ExecutionPath
from wright.domain.model.tool import ToolCall
from wright.infrastructure.tools.command.command import execute_command_tool
from wright.interfaces.commands import control_text
from wright.interfaces.i18n import error_text
from wright.interfaces.interaction import InteractionHub

model, directory = model_fixture, directory_fixture


@pytest.fixture
def service(directory):
    return directory.open(environment="local", interaction_broker=InteractionHub()).service


@pytest.fixture
def outside(tmp_path):
    folder = resolved(tmp_path) / "elsewhere"
    folder.mkdir()
    (folder / ".npmrc").write_text("token")
    return folder


def _run(service, line):
    action = interpret_control(line)
    return control_text(action, apply_control(service, action), {})


def _scope(service):
    return service.runtime.permissions.snapshot(service.runtime.session_state).scope


def test_a_file_is_opened_listed_and_closed_again(service, outside):
    file = outside / ".npmrc"
    before = _scope(service).shell_fingerprint("sandbox")
    assert "No file or folder" in _run(service, "/allow")
    assert f"{file} can be read in this session" in _run(service, f"/allow {file}")
    assert _scope(service).files == (file,)
    # A remembered command was approved without it.
    assert _scope(service).shell_fingerprint("sandbox") != before
    assert f"{file}  read, This conversation" in _run(service, "/allow")
    assert "no longer allowed" in _run(service, f"/allow remove {file}")
    assert _scope(service).files == () and _scope(service).shell_fingerprint("sandbox") == before


def test_a_folder_can_be_opened_for_writing(service, outside):
    assert "read and written" in _run(service, f"/allow write {outside}")
    assert outside in _scope(service).writable_roots and "read and write" in _run(service, "/allow")


def test_an_approved_command_carries_the_opened_file(service, outside):
    _run(service, f"/allow {outside / '.npmrc'}")
    runtime = service.runtime
    service.set_execution_policy(permission_mode="bypass")
    invocation = runtime.permissions.authorize(
        runtime.session_state, ToolCall("shell", {"command": "true"}, "call"), execute_command_tool,
        backend=runtime.agent.executor.backend, requires_execution=True,
    )
    try:
        assert invocation.resolution.grant.shell_files == (ExecutionPath("local", str(outside / ".npmrc")),)
    finally:
        invocation.execution.close()


def test_mistakes_are_explained(service, outside):
    for line, said in ((f"/allow {outside}/none", "There is no file"), (f"/allow remove {outside}", "is not allowed for this session")):
        with pytest.raises(SessionServiceError) as caught:
            _run(service, line)
        assert said in error_text(caught.value)
    with pytest.raises(ValueError, match="/allow write PATH"):
        _run(service, "/allow write")


def test_wrights_own_protected_files_cannot_be_opened(service):
    protected = next(path for path in map(Path, _scope(service).protected) if path.exists())
    with pytest.raises(SessionServiceError, match="Protected"):
        _run(service, f"/allow {protected}")
