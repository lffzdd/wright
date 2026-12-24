"""What a person sees of a file edit before allowing it."""

from __future__ import annotations

import pytest
from rich.text import Text

from tests.permission_helpers import memory_permissions
from wright.application.composition.capabilities import assemble_tool_capabilities
from wright.application.permission.workflow import AuthorizationWorkflow
from wright.application.tool_execution.dispatch import ToolDispatchService
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolCall
from wright.domain.policy import PermissionResponse
from wright.domain.policy.permission.settings import PermissionSettings
from wright.infrastructure.tools.file import (
    edit_file_tool,
    read_file_tool,
    write_file_tool,
)
from wright.interfaces.rendering.permission import request_rows

LINES = [f"line {number}" for number in range(1, 41)]


@pytest.fixture
def asked(tmp_path):
    """Run calls in a project with one file; returns what the person was shown for the last one."""
    (tmp_path / "a.txt").write_text("\n".join(LINES) + "\n", encoding="utf-8", newline="")
    session = Session.create("edit", tmp_path)
    prompts = []

    def answer(request):
        prompts.append(request.prompt)
        return PermissionResponse("deny")

    tools = {tool.name: tool for tool in (edit_file_tool, read_file_tool, write_file_tool)}
    service = ToolDispatchService(
        tools,
        assemble_tool_capabilities(
            session, None, None, workspace_dir=tmp_path, cwd_provider=session.get_cwd,
            permissions=memory_permissions(PermissionSettings(mode="default"), tmp_path),
        ),
        session=session, permission_workflow=AuthorizationWorkflow(approval_handler=answer),
    )

    def run(*calls):
        for number, (name, arguments) in enumerate(calls):
            service.execute([ToolCall(name, arguments, f"c{number}")])
        return prompts[-1]

    return run


def test_an_edit_is_shown_as_the_change_it_makes(asked):
    prompt = asked(("read", {"file": "a.txt"}), ("edit", {"file": "a.txt", "old_text": "line 20", "new_text": "line twenty"}))
    diff = prompt.change["diff"]
    assert "@@ -17,7 +17,7 @@" in diff
    assert " line 19\n-line 20\n+line twenty\n line 21\n" in diff
    assert (prompt.change["additions"], prompt.change["deletions"]) == (1, 1)
    assert prompt.to_dict()["change"]["diff"] == diff


def test_an_edit_after_reading_a_part_keeps_the_line_numbers_of_the_file(asked):
    prompt = asked(
        ("read", {"file": "a.txt", "start_line": 15, "end_line": 25}),
        ("edit", {"file": "a.txt", "old_text": "line 20", "new_text": "line twenty"}),
    )
    assert "@@ -17,7 +17,7 @@" in prompt.change["diff"]


def test_several_edits_are_one_change(asked):
    prompt = asked(("read", {"file": "a.txt"}), ("edit", {"file": "a.txt", "edits": [
        {"old_text": "line 2\n", "new_text": ""}, {"old_text": "line 30", "new_text": "thirty\nand more"},
    ]}))
    assert prompt.change["diff"].count("@@ -") == 2
    assert (prompt.change["additions"], prompt.change["deletions"]) == (2, 2)


def test_an_edit_of_an_unread_file_still_shows_both_texts(asked):
    prompt = asked(("edit", {"file": "a.txt", "old_text": "line 20", "new_text": "line twenty"}))
    assert "-line 20\n" in prompt.change["diff"] and "+line twenty\n" in prompt.change["diff"]
    assert "@@" not in prompt.change["diff"]  # where it is in the file is not known


def test_overwriting_a_file_shows_only_what_differs(asked):
    changed = "\n".join([*LINES[:-1], "the end"]) + "\n"
    prompt = asked(("read", {"file": "a.txt"}), ("write", {"file": "a.txt", "content": changed}))
    assert (prompt.change["additions"], prompt.change["deletions"]) == (1, 1)
    assert "line 5\n" not in prompt.change["diff"]


def test_a_new_file_is_all_additions(asked):
    prompt = asked(("write", {"file": "b.txt", "content": "one\ntwo\n"}))
    assert prompt.change["diff"].endswith("+one\n+two\n")


def test_the_question_is_asked_even_if_the_change_cannot_be_shown(asked, monkeypatch):
    def broken(*_args):
        raise ValueError("no")

    monkeypatch.setattr("wright.infrastructure.tools.file.edit.proposed_edit", broken)
    prompt = asked(("edit", {"file": "a.txt", "old_text": "a", "new_text": "b"}))
    assert prompt.change is None and prompt.tool_name == "edit"


def test_a_terminal_shows_the_change_in_colors_without_naming_the_file_again(asked):
    prompt = asked(("read", {"file": "a.txt"}), ("edit", {"file": "a.txt", "old_text": "line 20", "new_text": "line twenty"}))
    shown = next(value for _name, value in request_rows(prompt.to_dict()) if isinstance(value, Text))
    assert shown.plain.startswith("@@ ") and "+line twenty" in shown.plain
    assert {str(span.style) for span in shown.spans} >= {"green", "red"}
