"""What a person sees of a file edit before allowing it."""

from __future__ import annotations

import json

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
from wright.infrastructure.tools.file.notebook_edit import notebook_edit_tool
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

    tools = {tool.name: tool for tool in (edit_file_tool, read_file_tool, write_file_tool, notebook_edit_tool)}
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
            run.result = service.execute([ToolCall(name, arguments, f"c{number}")])[0].result
        return prompts[-1] if prompts else None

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


def test_an_edit_outside_the_part_that_was_read_still_shows_both_texts(asked):
    prompt = asked(
        ("read", {"file": "a.txt", "start_line": 1, "end_line": 5}),
        ("edit", {"file": "a.txt", "old_text": "line 20", "new_text": "line twenty"}),
    )
    assert "-line 20\n" in prompt.change["diff"] and "+line twenty\n" in prompt.change["diff"]
    assert "@@" not in prompt.change["diff"]  # where it is in the file is not known


def test_an_edit_of_a_file_that_was_not_read_shows_both_texts(asked):
    prompt = asked(("edit", {"file": "a.txt", "old_text": "line 20", "new_text": "line twenty"}))
    assert "-line 20\n" in prompt.change["diff"] and "+line twenty\n" in prompt.change["diff"]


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

    monkeypatch.setattr("wright.infrastructure.tools.file.edit.edit_diff", broken)
    prompt = asked(("read", {"file": "a.txt"}), ("edit", {"file": "a.txt", "old_text": "line 20", "new_text": "b"}))
    assert prompt.change is None and prompt.tool_name == "edit"


def test_a_terminal_shows_the_change_in_colors_without_naming_the_file_again(asked):
    prompt = asked(("read", {"file": "a.txt"}), ("edit", {"file": "a.txt", "old_text": "line 20", "new_text": "line twenty"}))
    shown = next(value for _name, value in request_rows(prompt.to_dict()) if isinstance(value, Text))
    assert shown.plain.startswith("@@ ") and "+line twenty" in shown.plain
    assert {str(span.style) for span in shown.spans} >= {"green", "red"}


READ = ("read", {"file": "a.txt"})


@pytest.mark.parametrize(("calls", "reason"), [
    ([("write", {"file": "a.txt", "content": "x"})], "read this path first"),
    ([("read", {"file": "a.txt", "start_line": 1, "end_line": 5}), ("write", {"file": "a.txt", "content": "x"})], "read the whole file"),
    ([READ, ("write", {"file": "a.txt", "content": "x", "overwrite": False})], "already exists"),
    ([READ, ("edit", {"file": "a.txt", "old_text": "line 99", "new_text": "x"})], "not found"),
    ([READ, ("edit", {"file": "a.txt", "old_text": "line 2", "new_text": "x"})], "ambiguous"),
    ([("edit", {"file": "gone.txt", "old_text": "a", "new_text": "x"})], "Not a file"),
    ([("write", {"file": ".", "content": "x"})], "directory"),
    ([("notebook_edit", {"file": "a.txt", "cell_id": "a", "new_source": "x"})], "read this path first"),
    ([READ, ("notebook_edit", {"file": "a.txt", "cell_id": "a", "new_source": "x"})], "Not a Jupyter notebook"),
])
def test_nobody_is_asked_about_an_edit_that_would_fail(asked, calls, reason):
    assert asked(*calls) is None
    assert not asked.result.ok and reason in asked.result.err


def test_a_refused_edit_names_the_file_as_the_project_does(asked):
    asked(("edit", {"file": "gone.txt", "old_text": "a", "new_text": "x"}))
    assert asked.result.display["error"] == {"code": "error.path_missing", "params": {"path": "gone.txt"}}


def test_a_file_that_changed_since_is_not_judged_by_its_old_text(asked, tmp_path):
    asked(READ)
    (tmp_path / "a.txt").write_text("something else, and longer\n" * 40, encoding="utf-8")
    prompt = asked(("edit", {"file": "a.txt", "old_text": "something", "new_text": "x"}))
    assert "-something" in prompt.change["diff"]


def test_a_cell_is_shown_as_the_change_to_its_source(asked, tmp_path):
    cell = {"cell_type": "code", "execution_count": None, "id": "load", "metadata": {}, "outputs": [], "source": ["a = 1\n", "b = 2"]}
    (tmp_path / "n.ipynb").write_text(json.dumps({"cells": [cell], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}), encoding="utf-8")
    prompt = asked(("read", {"file": "n.ipynb"}), ("notebook_edit", {"file": "n.ipynb", "cell_id": "load", "new_source": "a = 1\nb = 3"}))
    assert " a = 1\n-b = 2\n+b = 3\n" in prompt.change["diff"]
    assert prompt.preview == "replace cell load"
    names = [name for name, _value in request_rows(prompt.to_dict())]
    assert names.index("Preview") + 1 == names.index("Change")
