"""Allowing, afterwards and for the project, what a scheduled run was refused."""

import pytest

from tests.autonomy import test_run_conversations
from tests.autonomy.test_run_conversations import _Replies, runs  # noqa: F401
from tests.autonomy.test_work_recent import _Shared
from tests.responses import response
from tests.runtime_helpers import posix_only
from wright.application.composition import run_refusals
from wright.application.composition.capabilities import bind_local_runtime
from wright.application.composition.run_refusals import (
    allow_refused,
    refusals_of_run,
)
from wright.application.composition.settings import permission_defaults
from wright.application.permission.service import PermissionService
from wright.application.workspace.schedule_api import ScheduleApiError
from wright.domain.model.tool import ToolCall, ToolResult
from wright.infrastructure.config.permission_store import FilePermissionRepository
from wright.infrastructure.tools import tools

WRITE = [tool for tool in tools if tool.name in {"write", "shell"}]


@pytest.fixture
def project(runs, monkeypatch):  # noqa: F811
    """Runs under the permission files of the project, as they do outside tests."""
    monkeypatch.setattr(test_run_conversations, "memory_permissions", lambda _settings, project: bind_local_runtime(
        PermissionService(FilePermissionRepository(project)),
    ))
    monkeypatch.setattr(run_refusals, "open_autonomy_store", lambda _root, _source: _Shared(runs.store))

    def refused(name, **arguments):
        run_id = runs(_Replies(
            response(calls=[{"id": "c1", "name": name, "arguments": arguments}]), response(content="done", calls=[]),
        ), WRITE)
        return run_id, refusals_of_run(runs.workspace, run_id)["items"]

    refused.root = runs.workspace
    return refused


def test_a_file_outside_the_project_can_be_allowed_and_only_that_file(project):
    note, other = project.root.parent / "note.txt", project.root.parent / "other.txt"
    run_id, [item] = project("write", file=str(note), content="x")
    assert (item["kind"], item["target"], item["why"], item["allowed"]) == ("write", str(note.resolve()), "", False)
    assert not note.exists()

    [allowed] = allow_refused(project.root, run_id, item["id"])["items"]
    assert allowed["allowed"]
    allow_refused(project.root, run_id, item["id"])
    [row] = [row for row in permission_defaults(project.root).describe()["rules"] if row["scope"] == "project"]
    assert row["effect"] == "allow"

    assert project("write", file=str(note), content="x")[1] == []
    assert note.read_text() == "x"
    [still] = project("write", file=str(other), content="x")[1]
    assert still["target"] == str(other.resolve()) and not other.exists()


def test_nothing_else_can_be_allowed_through_a_run(project):
    run_id, _ = project("write", file=str(project.root.parent / "note.txt"), content="x")
    with pytest.raises(ScheduleApiError):
        allow_refused(project.root, run_id, "0" * 16)
    with pytest.raises(ScheduleApiError):
        refusals_of_run(project.root, "run_missing")


def test_what_a_rule_of_the_user_asks_about_is_told_and_not_offered(project):
    note = project.root.parent / "note.txt"
    permission_defaults(project.root).add_rule("write", "ask", "project")
    run_id, [item] = project("write", file=str(note), content="x")
    assert item["why"] == "each_time"
    with pytest.raises(ScheduleApiError):
        allow_refused(project.root, run_id, item["id"])
    assert not note.exists()


def test_a_command_that_asks_every_time_is_not_offered(project):
    _, [item] = project("shell", command="git push origin main")
    assert (item["kind"], item["target"], item["why"]) == ("command", "git push origin main", "each_time")


@posix_only  # PowerShell commands are not taken apart.
def test_in_ask_mode_a_command_is_offered_with_its_arguments(project):
    permission_defaults(project.root).set_mode("default")
    run_id, [item] = project("shell", command="touch made.txt")
    assert (item["kind"], item["target"], item["why"]) == ("commands", "touch made.txt", "")
    allow_refused(project.root, run_id, item["id"])
    assert project("shell", command="touch made.txt")[1] == []
    assert (project.root / "made.txt").exists()
    [still] = project("shell", command="touch another.txt")[1]
    assert still["target"] == "touch another.txt"


def _items(root, data):
    return run_refusals._items(ToolCall("c", "shell", {"command": "x"}), ToolResult.fail("no", data=data), permission_defaults(root))


def test_a_host_is_offered_with_its_port_unless_a_rule_or_its_address_forbids_it(tmp_path):
    def host(name, reason="not allowed"):
        [item] = _items(tmp_path, {"network_denials": [{"host": name, "port": 443, "reason": reason}]})
        return item["target"], item["why"]

    permission_defaults(tmp_path).add_rule("network(blocked.example)", "deny", "project")
    assert host("docs.example") == ("docs.example:443", "")
    assert host("blocked.example") == ("blocked.example:443", "rule")
    assert host("192.168.1.4")[1] == "rule"
    assert host("inside.example", "resolves to a local or private address")[1] == "unsafe"


def test_a_folder_is_offered_and_a_credential_is_not(tmp_path):
    [folder] = _items(tmp_path, {"sandbox_denial": {"path": "/a/b/c", "grant_write_directory": "/a/b"}})
    assert (folder["kind"], folder["target"], folder["why"]) == ("write", "/a/b", "")
    [key] = _items(tmp_path, {"sandbox_denial": {"path": "/a/.npmrc", "credential": True, "grant_file": "/a/.npmrc"}})
    assert (key["target"], key["why"]) == ("/a/.npmrc", "credential")
