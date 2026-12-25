"""What the agent still knows, and no longer counts on, when a session goes on in a new process."""

from __future__ import annotations

import json

import pytest

from tests.permission_helpers import memory_permissions
from wright.application.composition.capabilities import assemble_tool_capabilities
from wright.application.permission.workflow import AuthorizationWorkflow
from wright.application.tool_execution.dispatch import ToolDispatchService
from wright.domain.model.session import (
    Session,
)
from wright.domain.model.tool import ToolCall
from wright.domain.policy import PermissionResponse
from wright.domain.policy.permission.settings import PermissionSettings
from wright.infrastructure.tools.file import (
    edit_file_tool,
    read_file_tool,
    write_file_tool,
)

TOOLS = {tool.name: tool for tool in (edit_file_tool, read_file_tool, write_file_tool)}


class Work:
    def __init__(self, folder):
        self.folder, self.session, self.calls = folder, Session.create("work", folder), 0
        self.reopen()

    def reopen(self):
        """The tools of a new process, with the session as it was saved."""
        self.service = ToolDispatchService(
            TOOLS,
            assemble_tool_capabilities(
                self.session, None, None, workspace_dir=self.folder, cwd_provider=self.session.get_cwd,
                permissions=memory_permissions(PermissionSettings(mode="acceptEdits"), self.folder),
            ),
            session=self.session,
            permission_workflow=AuthorizationWorkflow(approval_handler=lambda _request: PermissionResponse("allow_once")),
        )

    def record(self, name, arguments, result=None):
        self.calls += 1
        call = ToolCall(name, arguments, f"c{self.calls}")
        self.session.record_assistant_turn("", {}, "tool_calls", [call])
        result = result or self.service.execute([call])[0].result
        self.session.record_tool_execution(call.id, result)
        self.session.append_message({
            "role": "tool", "tool_call_id": call.id, "content": json.dumps({"ok": result.ok, "err": result.err, "data": result.data}),
        })
        return result

    def __call__(self, name, **arguments):
        return self.record(name, arguments)


@pytest.fixture
def work(tmp_path):
    (tmp_path / "a.txt").write_text("one\ntwo\nthree\n", encoding="utf-8", newline="")
    return Work(tmp_path)


def test_a_file_that_was_read_can_be_overwritten(work):
    work("read", file="a.txt")
    work.reopen()
    assert work("write", file="a.txt", content="new\n").ok
    assert (work.folder / "a.txt").read_text() == "new\n"


def test_what_was_changed_since_is_followed(work):
    work("read", file="a.txt")
    work("edit", file="a.txt", old_text="two", new_text="2")
    work("edit", file=str(work.folder / "a.txt"), edits=[{"old_text": "one", "new_text": "1"}, {"old_text": "2", "new_text": "two"}])
    work("write", file="b.txt", content="b\n")
    work.reopen()
    assert work("write", file="a.txt", content="new\n").ok
    assert work("write", file="b.txt", content="new\n").ok


def test_a_file_read_in_parts_counts_as_read(work):
    assert work("read", file="a.txt", max_chars=5).data["truncated"]
    assert not work("read", file="a.txt", start_line=2, start_column=2).data["truncated"]
    work.reopen()
    assert work("write", file="a.txt", content="new\n").ok


@pytest.mark.parametrize("arguments", [{"end_line": 2}, {"start_line": 2}, {"max_chars": 5}])
def test_a_part_is_not_the_file(work, arguments):
    work("read", file="a.txt", **arguments)
    work.reopen()
    assert work("write", file="a.txt", content="new\n").data["reason"] in {"not_read", "incomplete"}


def test_a_file_changed_by_somebody_else_has_to_be_read_again(work):
    work("read", file="a.txt")
    (work.folder / "a.txt").write_text("theirs\n")
    work.reopen()
    assert work("write", file="a.txt", content="new\n").data["reason"] == "stale"
    assert (work.folder / "a.txt").read_text() == "theirs\n"


def test_an_unread_file_and_one_of_the_same_name_stay_unread(work):
    (work.folder / "sub").mkdir()
    (work.folder / "sub" / "a.txt").write_text("one\ntwo\nthree\n")
    work("read", file="a.txt")
    work.reopen()
    assert work("write", file="sub/a.txt", content="new\n").data["reason"] == "not_read"


def test_windows_line_ends_are_kept(work):
    (work.folder / "a.txt").write_bytes(b"one\r\ntwo\r\n")
    work("read", file="a.txt")
    work("edit", file="a.txt", old_text="one\ntwo", new_text="1\n2")
    work.reopen()
    assert work("write", file="a.txt", content="x\ny\n").ok
    assert (work.folder / "a.txt").read_bytes() == b"x\r\ny\r\n"
