"""How tool calls and their results read in the terminal."""

from __future__ import annotations

import io

import pytest
from rich.console import Console

from wright.domain.model.tool import ToolCall, ToolResult
from wright.infrastructure.tools.file.diff import edit_diff
from wright.interfaces.cli.console_renderer import ConsoleRenderer
from wright.interfaces.i18n import set_locale
from wright.interfaces.rendering.tool import call_subject, outcome, shorten, shown_call
from wright.interfaces.tui.format import _tool_body, _tool_title
from wright.interfaces.tui.view_models import ToolView


@pytest.fixture(autouse=True)
def _english():
    set_locale("en")


def _console(name, arguments, result, *, call_id="c1", width=100) -> str:
    renderer = ConsoleRenderer()
    renderer._console = Console(file=io.StringIO(), width=width, color_system=None)
    renderer.on_tool_result(ToolCall(name, arguments, call_id), result)
    return renderer._console.file.getvalue().strip("\n")


def _tui(name, arguments, result: ToolResult) -> tuple[str, str]:
    view = ToolView(key="c1", name=name, arguments=arguments)
    view.settle(result.to_dict())
    console = Console(file=io.StringIO(), width=100, color_system=None)
    console.print(_tool_body(view))
    return _tool_title(view).plain, console.file.getvalue()


FILE = {"content": "     1\timport os\n     2\tprint(1)\n", "start_line": 1, "start_column": 1, "end_line": 2,
        "next_start_line": None, "next_start_column": None, "truncated": False}


def test_reading_a_file_says_how_much_and_keeps_the_text_out_of_the_console():
    assert _console("read", {"file": "src/a.py"}, ToolResult.success(FILE)) == "✓ read · src/a.py · 2 lines"
    title, body = _tui("read", {"file": "src/a.py"}, ToolResult.success(FILE))
    assert title == "◆ Read src/a.py · 2 lines"
    assert "import os" in body and "next_start_line" not in body


@pytest.mark.parametrize(("name", "data", "summary", "detail"), [
    ("read", {**FILE, "start_line": 40, "end_line": 60}, "lines 40–60", "import os"),
    ("read", {**FILE, "unchanged": True}, "unchanged since last read", ""),
    ("read", {"type": "image", "width": 40, "height": 30, "size": 1}, "40×30", ""),
    ("grep", {"matches": [{"path": "a.py", "line": 3, "column": 1, "text": "  x = 1"}]}, "1 match", "a.py:3: x = 1"),
    ("grep", {"matches": [], "note": "Nothing was found"}, "0 matches", "Nothing was found"),
    ("glob", {"matches": [{"path": "a.py", "type": "file"}] * 2, "truncated": True}, "2+ paths", "a.py"),
    ("ls", {"directory": ".", "entries": [{"name": "src", "type": "directory"}, {"name": "a.py", "type": "file"}]}, "2 entries", "src/"),
    ("web_search", {"results": [{"title": "Docs", "url": "https://a.example", "snippet": "s"}]}, "1 result", "Docs  https://a.example"),
    ("web_fetch", {"url": "https://a.example", "content": "page", "total_chars": 1200, "title": "Home"}, "Home", "page"),
    ("code_lookup", {"symbols": ["1: class A"]}, "1 symbol", "1: class A"),
    ("load_skill", {"skill_id": "review", "name": "Review", "body": "steps"}, "Review", "steps"),
])
def test_what_was_found_is_said_in_a_few_words(name, data, summary, detail):
    shown = outcome(name, data)
    assert shown.summary == summary and shown.quiet
    assert detail in shown.detail.plain


def test_a_command_shows_the_end_of_its_output():
    output = "\n".join(f"line {number}" for number in range(40))
    said = _console("shell", {"command": "make all"}, ToolResult.success({"returncode": 0, "output": output, "offset": 0, "cwd": "."}))
    lines = said.split("\n")
    assert lines[0] == "✓ shell · $ make all"
    assert lines[1] == "    … 25 more lines" and lines[-1] == "    line 39"
    assert "returncode" not in said and "line 24" not in said


def test_a_failed_command_shows_its_output_and_the_reason():
    said = _console("shell", {"command": "make"}, ToolResult.fail("Command exited with code 2", data={"returncode": 2, "output": "no rule\n"}))
    assert said.split("\n")[0] == "✗ shell · $ make"
    assert "no rule" in said and "code 2" in said


def test_a_refused_call_shows_the_reason_and_no_internal_data():
    refused = ToolResult.fail("Approval denied: deny", data={"permission": {"decision": "deny"}, "display_code": "permission.approval_denied"})
    said = _console("shell", {"command": "make"}, refused)
    assert said.split("\n")[0] == "✗ shell · $ make" and len(said.split("\n")) == 2
    assert "permission" not in _tui("shell", {"command": "make"}, refused)[1]


def test_the_persons_own_command_shows_everything():
    output = "\n".join(f"line {number}" for number in range(40))
    said = _console("shell", {"command": "ls"}, ToolResult.success({"returncode": 0, "output": output}), call_id="own_1")
    assert "line 0\n" in said and "more lines" not in said


def test_a_change_shows_its_size_and_names_the_file_once():
    change = ToolResult.success({"message": "File updated", "new_errors": ["a.py:1: bad"]}, display=edit_diff("a\n", "b\n", "/tmp/a.py"))
    said = _console("edit", {"file": "/tmp/a.py"}, change)
    assert said.split("\n")[0] == "✓ edit · /tmp/a.py · +1 −1"
    assert "-a" in said and "+b" in said and "a.py:1: bad" in said
    assert "--- a" not in said and "+++" not in said


def test_removed_and_added_lines_that_look_like_headers_stay():
    change = outcome("edit", {}, edit_diff("-- old\n", "++ new\n", "a.sql"))
    assert "--- old" in change.detail.plain and "+++ new" in change.detail.plain


def test_a_plan_is_a_list():
    steps = [{"title": "Look", "status": "completed", "note": ""}, {"title": "Fix", "status": "in_progress", "note": "now"}]
    said = _console("update_plan", {}, ToolResult.success("Plan updated", display={"objective": "", "steps": steps}))
    assert said.split("\n") == ["✓ plan · 1 of 2 done", "    ✓ Look", "    ▸ Fix (now)"]


def _plan_result(*states, titles=("Look", "Fix")):
    steps = [{"title": title, "status": status, "note": ""} for title, status in zip(titles, states, strict=True)]
    return ToolResult.success("Plan updated", display={"objective": "", "steps": steps})


def test_a_plan_that_moves_on_shows_the_step_it_is_at():
    renderer = ConsoleRenderer()
    renderer._console = Console(file=io.StringIO(), width=100, color_system=None)

    def said(result):
        renderer._console.file = io.StringIO()
        renderer.on_tool_result(ToolCall("update_plan", {}, "c"), result)
        return renderer._console.file.getvalue().strip("\n").split("\n")

    renderer.on_turn_started()
    assert said(_plan_result("in_progress", "pending")) == ["✓ plan · 0 of 2 done", "    ▸ Look", "    ○ Fix"]
    assert said(_plan_result("completed", "in_progress")) == ["✓ plan · 1 of 2 done", "    ▸ Fix"]
    assert said(_plan_result("completed", "in_progress", titles=("Look", "Repair"))) == [
        "✓ plan · 1 of 2 done", "    ✓ Look", "    ▸ Repair"]
    assert said(_plan_result("completed", "completed", titles=("Look", "Repair"))) == ["✓ plan · 2 of 2 done"]
    renderer.on_turn_started()
    assert len(said(_plan_result("completed", "completed", titles=("Look", "Repair")))) == 3


def test_a_change_the_person_just_approved_is_not_printed_again():
    renderer = ConsoleRenderer()
    renderer._console = Console(file=io.StringIO(), width=100, color_system=None)

    def said(patch, **data):
        renderer._console.file = io.StringIO()
        result = ToolResult.success(data or None, display={"diff": patch, "additions": 1, "deletions": 1})
        renderer.on_tool_result(ToolCall("edit", {"file": "a.py"}, "c"), result)
        return renderer._console.file.getvalue().strip("\n").split("\n")

    patch = "--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-old\n+new\n"
    renderer.on_turn_started()
    renderer.present_permission({"tool_name": "edit", "subject": "a.py", "change": {"diff": patch}}, answers=False)
    assert "+new" in renderer._console.file.getvalue()
    assert said(patch) == ["✓ edit · a.py · +1 −1"]
    assert "    +other" in said(patch.replace("+new", "+other"))


def test_unknown_results_are_named_values_without_the_empty_ones():
    said = _console("mcp__x__status", {"id": "7"}, ToolResult.success({"state": "open", "owner": None, "tags": ["a", "b"], "nested": {"k": 1}}))
    assert said.split("\n") == ["✓ mcp__x__status · 7", "    state: open", "    tags: a, b", '    nested: {"k": 1}']


def test_text_from_a_tool_is_shown_as_it_is():
    said = _console("mcp__x__read", {"id": "[/bold]"}, ToolResult.success({"content": "why [/x] [bold]it[/bold]"}))
    assert "why [/x] [bold]it[/bold]" in said and "· [/bold]" in said


def test_a_wrapped_call_shows_the_tool_it_runs():
    assert shown_call("call_tool", {"name": "grep", "arguments": {"pattern": "x"}}) == ("grep", {"pattern": "x"})
    said = _console("call_tool", {"name": "grep", "arguments": {"pattern": "x"}}, ToolResult.success({"matches": []}))
    assert said == '✓ grep · "x" · 0 matches'


@pytest.mark.parametrize(("arguments", "subject"), [
    ({"file": "src/deep/down/a.py"}, "src/deep/down/a.py"),
    ({"file": "/Users/me/project/src/a.py"}, "…/src/a.py"),
    ({"file": "C:\\work\\project\\a.py"}, "…/project/a.py"),
    ({"pattern": "TODO", "path": "src"}, '"TODO"'),
    ({"command": "echo a\necho b"}, "$ echo a echo b"),
    ({"depth": 3}, ""),
])
def test_the_subject_of_a_call(arguments, subject):
    assert call_subject("tool", arguments) == subject


def test_shortening_leaves_short_text_alone():
    text = outcome("tool", "one\ntwo").detail
    assert shorten(text, 2).plain == "one\ntwo"
    assert shorten(text, 1).plain == "one\n… 1 more line"


def _ran(code: int, output: str, **more) -> ToolResult:
    data = {"output": output, "returncode": code, "truncated": False, **more}
    return ToolResult.success(data) if code == 0 else ToolResult.fail(f"Command exited with code {code}", data=data)


@pytest.mark.parametrize(("result", "note"), [
    (_ran(0, "1\n2\n"), "2 lines"), (_ran(0, ""), "no output"), (_ran(0, "1\n", truncated=True), "long output"),
    (_ran(3, "boom\n"), "exit code 3"), (ToolResult.fail("No such\nfolder"), "No such"),
])
def test_the_title_of_a_command_says_how_it_went(result, note):
    assert _tui("shell", {"command": "make"}, result)[0] in {f"◆ Run make · {note}", f"✗ Run make · {note}"}
    assert _tui("shell", {"command": "make"}, result)[0].startswith("◆") is result.ok


def test_an_exit_code_is_told_in_the_interface_language():
    set_locale("zh-CN")
    assert "退出码 3" in _console("shell", {"command": "make"}, _ran(3, "boom\n"))
    assert "退出码 3" in _tui("shell", {"command": "make"}, _ran(3, "boom\n"))[1]


def test_an_answered_question_shows_its_answer_once():
    result = ToolResult.success({"question": "Add a footer?", "answer": "Yes"})
    assert _console("ask_user", {"question": "Add a footer?"}, result) == "✓ ask_user · Add a footer? · Yes"


@pytest.mark.parametrize("name, arguments, data, display, subject", [
    ("shell_output", {"command_id": "cmd_1"}, {"command_id": "cmd_1", "description": "node\nserver.js", "output": ""}, None, "$ node server.js"),
    ("shell_kill", {"command_id": "cmd_1"}, {"command_id": "cmd_1", "description": "node server.js"}, None, "$ node server.js"),
    ("browser_act", {"action": "click", "ref": "e7"}, {"page": "x"}, {"subject": 'click button "Add"'}, 'click button "Add"'),
    ("browser_act", {"action": "click", "ref": "e7"}, {"page": "x"}, None, "click"),
])
def test_a_row_says_what_an_id_stands_for(name, arguments, data, display, subject):
    tool = ToolView("1", name, arguments, status="done", result=data, display=display)
    assert _tool_title(tool).plain.endswith(f" {subject}")
    said = _console(name, arguments, ToolResult.success(data, display=display))
    assert f" · {subject}" in said


def test_a_long_command_is_named_in_the_agents_words():
    arguments = {"command": "python3 - <<'PY'\nimport sqlite3\nPY", "description": "Revenue by city"}
    title, body = _tui("shell", arguments, _ran(0, "1\n"))
    assert title.startswith("◆ Run Revenue by city") and "import sqlite3" in body
    assert "shell · Revenue by city · $ python3 - <<'PY' import sqlite3" in _console("shell", arguments, _ran(0, "1\n"))


def test_looking_back_is_said_in_words():
    title, _ = _tui("read_result", {"id": "msg_7"}, ToolResult.success({"content": "212 passed"}))
    assert "Look back at" in title and "read_result" not in title
