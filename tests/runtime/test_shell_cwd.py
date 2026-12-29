"""The folder one shell call runs in."""

from __future__ import annotations

import json

import pytest

from tests.responses import response
from tests.test_compaction import ScriptLLM
from wright.application.command.execution import CommandExecution
from wright.application.composition.agent_factory import create_agent
from wright.application.execution.identity import bind_identity
from wright.application.permission.workflow import AuthorizationWorkflow
from wright.application.session_runtime.live_resources import RuntimeResources
from wright.domain.model.session import Session
from wright.domain.policy.permission.settings import PermissionSettings
from wright.domain.policy.permission.types import PermissionResponse
from wright.infrastructure.tools.command.command import execute_command_tool

pytestmark = pytest.mark.skipif("sys.platform == 'win32'")


def _run(tmp_path, *calls):
    """The results of these calls, one reply after the other."""
    (tmp_path / "web" / "src").mkdir(parents=True, exist_ok=True)
    (tmp_path / "docs").mkdir(exist_ok=True)
    session = Session.create("cwd", tmp_path, execution_mode="host")  # what a sandbox adds makes no difference here
    workflow = AuthorizationWorkflow(settings=PermissionSettings(mode="bypass"), execution_mode="host",
                                     approval_handler=lambda request: PermissionResponse("allow_once"))
    resources = RuntimeResources(session.session_id)
    resources.identity = bind_identity(session)
    resources.commands = CommandExecution(session, resources.identity)
    replies = [response(calls=[{"id": f"c{index}", "name": "shell", "arguments": call}]) for index, call in enumerate(calls)]
    create_agent(ScriptLLM([*replies, response(content="done")]), [execute_command_tool], session,
                 permission_workflow=workflow, runtime_resources=resources).run("go")
    return [session.tool_executions[f"c{index}"].result for index in range(len(calls))]


def _where(tmp_path, result):
    return str((result.data or {}).get("output", "")).strip().removeprefix(str(tmp_path.resolve())).strip("/")


def test_a_folder_is_for_one_call_and_counts_from_the_project(tmp_path):
    results = _run(tmp_path, {"command": "pwd", "cwd": "web"}, {"command": "pwd"}, {"command": "cd web"},
                   {"command": "pwd", "cwd": "docs"}, {"command": "pwd", "cwd": "web"}, {"command": "pwd", "cwd": "src"},
                   {"command": "pwd", "cwd": str(tmp_path / "docs")}, {"command": "pwd"})
    assert [_where(tmp_path, result) for result in results] == ["web", "", "", "docs", "web", "web/src", "docs", "web"]
    # The result shows where the next call starts, not where this one ran.
    assert [result.data["cwd"] for result in results] == [".", ".", "web", "web", "web", "web", "web", "web"]


@pytest.mark.parametrize(("folder", "says"), [("nosuch", "is not a folder"), ("..", "outside the folders"), ("/", "outside the folders")])
def test_a_folder_that_cannot_be_used_runs_nothing(tmp_path, folder, says):
    [result] = _run(tmp_path, {"command": "touch ran", "cwd": folder})
    assert not result.ok and says in result.err
    assert not (tmp_path / "ran").exists() and not (tmp_path.parent / "ran").exists()


def test_entering_the_folder_again_says_that_the_command_is_in_it(tmp_path):
    first, again, both = _run(tmp_path, {"command": "cd web && pwd"}, {"command": "cd web && pwd"},
                              {"command": "cd web && pwd", "cwd": "web"})
    assert first.ok
    for result in (again, both):
        assert not result.ok and "already started in web" in result.data["message"]
    json.dumps(both.data)
