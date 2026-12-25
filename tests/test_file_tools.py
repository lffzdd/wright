from __future__ import annotations

import os
from dataclasses import replace

import pytest

from tests.permission_helpers import authorize_directory
from tests.runtime_helpers import tool_runtime_for_session
from wright.application.composition.capabilities import assemble_tool_capabilities
from wright.application.permission.workflow import AuthorizationWorkflow
from wright.application.tool_execution.dispatch import ToolDispatchService
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolCall
from wright.domain.model.tool_runtime import LastRequest
from wright.domain.policy import (
    PermissionResponse,
)
from wright.domain.protocol import build_tool_results_messages
from wright.infrastructure.tools.file import (
    FILE_UNCHANGED,
    FileView,
    _remembered_file_view,
    edit_file,
    edit_file_tool,
    glob_files,
    grep_files,
    list_directory,
    read_file,
    read_file_tool,
    write_file,
    write_file_tool,
)


def _runtime(tmp_path):
    return tool_runtime_for_session(
        Session.create("file tools", tmp_path), workspace_dir=tmp_path
    )


def test_list_directory_is_sorted_bounded_and_hides_dotfiles(tmp_path):
    (tmp_path / "b.txt").write_text("b", encoding="utf-8", newline="")
    (tmp_path / "a.txt").write_text("a", encoding="utf-8", newline="")
    (tmp_path / ".secret").write_text("x", encoding="utf-8", newline="")
    (tmp_path / "dir").mkdir()

    result = list_directory(runtime=_runtime(tmp_path), max_entries=2)

    assert result.ok
    assert [entry["name"] for entry in result.data["entries"]] == ["a.txt", "b.txt"]
    assert result.data["truncated"] is True


def test_glob_and_grep_have_distinct_structured_results(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("needle = 1\n", encoding="utf-8", newline="")
    (tmp_path / "src" / "b.txt").write_text("needle\n", encoding="utf-8", newline="")
    runtime = _runtime(tmp_path)

    paths = glob_files("**/*.py", runtime=runtime)
    matches = grep_files("needle", glob="*.py", runtime=runtime)

    assert paths.ok and paths.data["matches"] == [{"path": "src/a.py", "type": "file"}]
    assert matches.ok
    assert matches.data["matches"] == [
        {"path": "src/a.py", "line": 1, "column": 1, "text": "needle = 1"}
    ]


def test_read_file_supports_line_ranges_and_continuation(tmp_path):
    (tmp_path / "a.txt").write_text("one\ntwo\nthree\n", encoding="utf-8", newline="")

    ranged = read_file("a.txt", start_line=2, end_line=3, runtime=_runtime(tmp_path))
    clipped = read_file("a.txt", start_line=2, max_chars=2, runtime=_runtime(tmp_path))

    assert ranged.ok and ranged.data["content"] == "2|two\n3|three\n"
    assert ranged.data["start_line"] == 2 and ranged.data["end_line"] == 3
    assert clipped.data["content"] == "2|tw"
    assert clipped.data["truncated"] is True
    assert clipped.data["next_start_line"] == 2
    assert clipped.data["next_start_column"] == 3
    continued = read_file(
        "a.txt", start_line=2, start_column=3, runtime=_runtime(tmp_path)
    )
    assert continued.data["content"] == "2|o\n3|three\n"


def test_relative_file_paths_follow_session_cwd(tmp_path):
    nested = tmp_path / "nested"
    nested.mkdir()
    (nested / "a.txt").write_text("inside", encoding="utf-8", newline="")
    session = Session.create("file tools", tmp_path)
    session.set_cwd(nested)
    runtime = tool_runtime_for_session(session, workspace_dir=tmp_path)

    result = read_file("a.txt", runtime=runtime)
    ungranted = read_file("../../outside.txt", runtime=runtime)

    assert result.ok and result.data["content"] == "1|inside"
    assert not ungranted.ok


def test_once_allow_writes_outside_via_invocation_grant(tmp_path):
    workspace = tmp_path / "workspace"
    extra = tmp_path / "extra"
    workspace.mkdir()
    extra.mkdir()
    target = extra / "a.txt"
    session = Session.create("outside once", workspace)
    result = _file_executor(
        session,
        [write_file_tool],
        handler=lambda request: PermissionResponse("allow_once"),
    ).execute([
        ToolCall("write", {"file": str(target), "content": "hello\n"}, "c1")
    ])[0].result

    assert result.ok
    assert target.read_text(encoding="utf-8") == "hello\n"
    assert result.data["file"] == str(target.resolve())


def test_granted_extra_root_allows_edit_and_glob_with_absolute_paths(tmp_path):
    workspace = tmp_path / "workspace"
    extra = tmp_path / "extra"
    workspace.mkdir()
    extra.mkdir()
    (extra / "a.txt").write_text("old line\n", encoding="utf-8", newline="")
    session = Session.create("extra root", workspace)
    authorize_directory(session, extra)
    runtime = tool_runtime_for_session(session, workspace_dir=workspace)

    assert read_file(str(extra / "a.txt"), runtime=runtime).ok
    edited = edit_file(str(extra / "a.txt"), "old line\n", "new line\n", runtime=runtime)
    listed = glob_files("*.txt", directory=str(extra), runtime=runtime)

    assert edited.ok and edited.data["replacements"] == 1
    assert extra.joinpath("a.txt").read_text(encoding="utf-8") == "new line\n"
    assert listed.ok
    assert listed.data["matches"] == [
        {"path": str((extra / "a.txt").resolve()), "type": "file"}
    ]


def test_read_outside_asks_until_permission_allows(tmp_path):
    workspace = tmp_path / "workspace"
    extra = tmp_path / "extra"
    workspace.mkdir()
    extra.mkdir()
    # Closed to sandboxed commands as well, so reading it is a question.
    (extra / ".env").write_text("secret\n", encoding="utf-8", newline="")
    session = Session.create("read outside", workspace)
    denied = _file_executor(
        session, [read_file_tool]
    ).execute([ToolCall("read", {"file": str(extra / ".env")}, "c1")])[0].result
    allowed = _file_executor(
        session,
        [read_file_tool],
        handler=lambda request: PermissionResponse("allow_once"),
    ).execute([ToolCall("read", {"file": str(extra / ".env")}, "c2")])[0].result

    assert not denied.ok
    assert "path_outside_scope" in denied.data["permission"]["risk_flags"]
    assert allowed.ok
    assert allowed.data["content"] == "1|secret\n"


def test_always_allow_outside_write_then_edit_in_same_extra_root(tmp_path):
    workspace = tmp_path / "workspace"
    extra = tmp_path / "extra"
    workspace.mkdir()
    extra.mkdir()
    session = Session.create("always extra", workspace)

    decisions = iter(("allow_session_directory_write", "allow_once", "allow_once"))

    def grant_then_allow(request):
        return PermissionResponse(next(decisions))

    executor = _file_executor(
        session, [write_file_tool, read_file_tool, edit_file_tool], handler=grant_then_allow
    )
    written = executor.execute([
        ToolCall(
            "write",
            {"file": str(extra / "a.txt"), "content": "old line\n"},
            "c1",
        )
    ])[0].result
    read = executor.execute([
        ToolCall("read", {"file": str(extra / "a.txt")}, "c2")
    ])[0].result
    edited = executor.execute([
        ToolCall(
            "edit",
            {
                "file": str(extra / "a.txt"),
                "old_text": "old line\n",
                "new_text": "new line\n",
            },
            "c3",
        )
    ])[0].result

    assert written.ok and read.ok and edited.ok
    assert any(rule.kind == "directory" and rule.root == str(extra.resolve()) for rule in session.authorization.rules)
    assert extra.joinpath("a.txt").read_text(encoding="utf-8") == "new line\n"


def _file_executor(session, tools, handler=None):
    resolver = AuthorizationWorkflow(approval_handler=handler)
    return ToolDispatchService(
        {tool.name: tool for tool in tools},
        assemble_tool_capabilities(
            session, None, None,
            workspace_dir=session.workspace_dir,
            cwd_provider=session.get_cwd,
        ),
        session=session,
        permission_workflow=resolver,
    )


def test_edit_file_replaces_unique_text_and_rejects_ungranted_escape(tmp_path):
    (tmp_path / "a.txt").write_text("old line\n", encoding="utf-8", newline="")
    runtime = _runtime(tmp_path)
    assert read_file("a.txt", runtime=runtime).ok

    result = edit_file("a.txt", "old line\n", "new line\n", runtime=runtime)
    escaped = edit_file("../../outside.txt", "a", "b", runtime=runtime)
    missing = edit_file("a.txt", "missing", "x", runtime=runtime)

    assert result.ok and result.data["replacements"] == 1
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "new line\n"
    assert not escaped.ok and "outside" in escaped.err
    assert not missing.ok and "not found" in missing.err
    assert missing.data["reason"] == "not_found"
    assert missing.data["line_count"] == 1
    assert missing.data["occurrences"] == []


def test_edit_file_rejects_ambiguous_matches_with_nearby_context(tmp_path):
    (tmp_path / "a.txt").write_text("alpha foo\nfoo\nomega foo\n", encoding="utf-8", newline="")
    runtime = _runtime(tmp_path)
    assert read_file("a.txt", runtime=runtime).ok
    result = edit_file("a.txt", "foo", "bar", runtime=runtime)
    assert not result.ok
    assert "ambiguous" in result.err
    assert result.data["reason"] == "ambiguous"
    assert result.data["count"] == 3
    assert [item["line"] for item in result.data["occurrences"]] == [1, 2, 3]
    assert "1|alpha foo" in result.data["occurrences"][0]["preview"]
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "alpha foo\nfoo\nomega foo\n"


def test_edit_file_replace_all_replaces_every_occurrence(tmp_path):
    (tmp_path / "a.txt").write_text("foo\nfoo\nfoo\n", encoding="utf-8", newline="")
    runtime = _runtime(tmp_path)
    assert read_file("a.txt", runtime=runtime).ok
    result = edit_file(
        "a.txt", "foo", "bar", replace_all=True, runtime=runtime
    )
    assert result.ok and result.data["replacements"] == 3
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "bar\nbar\nbar\n"


def test_edit_file_not_found_reports_whitespace_mismatch(tmp_path):
    (tmp_path / "a.txt").write_text("hello world\n", encoding="utf-8", newline="")
    runtime = _runtime(tmp_path)
    assert read_file("a.txt", runtime=runtime).ok
    result = edit_file(
        "a.txt", "  hello world  ", "hi", runtime=runtime
    )
    assert not result.ok
    assert result.data["reason"] == "not_found"
    assert result.data["whitespace_differs"] is True
    assert result.data["occurrences"][0]["line"] == 1
    assert "1|hello world" in result.data["occurrences"][0]["preview"]


_CODE = """import a

const check = (value) => {
\tif (value < 0) {
\t\tthrow new Error(`Expected \\`value\\`, got ${value}`);
\t}
};

const other = (value) => {
\treturn value;
};
"""


@pytest.mark.parametrize(("wrong", "line"), [
    (("\\`", "\\\\`"), 5),  # an escape too many, as models write them
    (("\t\t", "    "), 5),
    (("value < 0", "value <= 0"), 4),
])
def test_a_failed_edit_shows_the_nearest_text_and_what_differs(tmp_path, wrong, line):
    (tmp_path / "a.ts").write_text(_CODE, encoding="utf-8", newline="")
    asked = "\n".join(_CODE.splitlines()[2:7]).replace(*wrong)
    data = edit_file("a.ts", edits=[
        {"old_text": "import a\n", "new_text": ""}, {"old_text": asked, "new_text": ""},
    ], runtime=_runtime(tmp_path)).data
    assert data["edit_index"] == 1
    closest = data["closest"]
    assert (closest["start_line"], closest["end_line"]) == (3, 7)
    assert closest["first_difference"]["line"] == line
    assert closest["first_difference"]["file"] == _CODE.splitlines()[line - 1]
    assert closest["first_difference"]["old_text"] == asked.splitlines()[line - 3]
    assert "7|};" in closest["text"]


def test_one_mistyped_line_is_found_and_unrelated_text_is_not(tmp_path):
    (tmp_path / "a.ts").write_text(_CODE, encoding="utf-8", newline="")
    runtime = _runtime(tmp_path)
    assert edit_file("a.ts", "const chekc = (value) => {", "", runtime=runtime).data["closest"]["start_line"] == 3
    assert "closest" not in edit_file("a.ts", "SELECT name FROM people", "", runtime=runtime).data


def test_an_edit_whose_text_an_earlier_one_replaced_says_so(tmp_path):
    (tmp_path / "a.txt").write_text("one two\n", encoding="utf-8", newline="")
    result = edit_file("a.txt", edits=[
        {"old_text": "one", "new_text": "1"}, {"old_text": "one two", "new_text": "x"},
    ], runtime=_runtime(tmp_path))
    assert "earlier edit" in str(result)
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "one two\n"


def test_edit_file_caps_ambiguous_previews(tmp_path):
    (tmp_path / "a.txt").write_text("foo\n" * 6, encoding="utf-8", newline="")
    runtime = _runtime(tmp_path)
    assert read_file("a.txt", runtime=runtime).ok
    result = edit_file("a.txt", "foo", "bar", runtime=runtime)
    assert not result.ok
    assert result.data["count"] == 6
    assert len(result.data["occurrences"]) == 5
    assert result.data["truncated"] is True


def test_edit_needs_the_exact_text_and_no_earlier_read(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("one\ntwo\nthree\n", encoding="utf-8", newline="")
    runtime = _runtime(tmp_path)

    unseen = edit_file("a.txt", "two\n", "TWO\n", runtime=runtime)
    assert unseen.ok and "note" not in unseen.data
    assert not edit_file("a.txt", "four\n", "x\n", runtime=runtime).ok
    # One line of it was known, not the rest, so it cannot be replaced as a whole.
    blind = write_file("a.txt", "all new\n", runtime=runtime)
    assert not blind.ok and blind.data["reason"] == "incomplete"
    assert path.read_text(encoding="utf-8") == "one\nTWO\nthree\n"

    assert read_file("a.txt", runtime=runtime).ok
    assert edit_file("a.txt", "one\n", "ONE\n", runtime=runtime).ok
    assert write_file("a.txt", "all new\n", runtime=runtime).ok


def test_edit_says_when_the_file_changed_since_it_was_read(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("mine\nother\n", encoding="utf-8", newline="")
    runtime = _runtime(tmp_path)
    assert read_file("a.txt", runtime=runtime).ok
    path.write_text("mine\nchanged by the user\n", encoding="utf-8", newline="")

    edited = edit_file("a.txt", "mine\n", "MINE\n", runtime=runtime)

    assert edited.ok and "had changed" in edited.data["note"]
    assert path.read_text(encoding="utf-8") == "MINE\nchanged by the user\n"
    assert write_file("a.txt", "all new\n", runtime=runtime).data["reason"] == "incomplete"


def test_write_file_grounds_a_follow_up_edit(tmp_path):
    runtime = _runtime(tmp_path)
    assert write_file("a.txt", "old line\n", runtime=runtime).ok
    result = edit_file("a.txt", "old line\n", "new line\n", runtime=runtime)
    assert result.ok
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "new line\n"


def test_write_file_creates_without_a_prior_read(tmp_path):
    runtime = _runtime(tmp_path)
    result = write_file("a.txt", "hello\n", runtime=runtime)
    assert result.ok
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "hello\n"


def test_write_and_edit_put_the_patch_in_display_not_model_data(tmp_path):
    runtime = _runtime(tmp_path)
    created = write_file("a.txt", "hello\n", runtime=runtime)
    assert created.ok
    assert created.data == {"message": "File written", "file": "a.txt", "chars": 6}
    assert "diff" not in created.data
    assert created.display["additions"] == 1 and created.display["deletions"] == 0
    assert "+hello" in created.display["diff"]
    message = build_tool_results_messages([
        (ToolCall("write", {"file": "a.txt", "content": "hello\n"}, "c1"), created),
    ])[0]
    assert "display" not in message["content"]
    assert "+hello" not in message["content"]

    overwritten = write_file("a.txt", "world\n", runtime=runtime)
    assert overwritten.ok
    assert "diff" not in overwritten.data
    assert "-hello" in overwritten.display["diff"]
    assert "+world" in overwritten.display["diff"]

    edited = edit_file("a.txt", "world\n", "there\n", runtime=runtime)
    assert edited.ok
    assert "diff" not in edited.data
    assert edited.data["additions"] == 1 and edited.data["deletions"] == 1
    assert "-world" in edited.display["diff"] and "+there" in edited.display["diff"]
    assert "display" not in edited.to_model_dict()
    assert "diff" not in edited.to_model_dict()["data"]


def test_write_file_requires_a_complete_read_to_overwrite(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("old line\nand another\n", encoding="utf-8", newline="")
    runtime = _runtime(tmp_path)

    unread = write_file("a.txt", "new line\n", runtime=runtime)
    assert not unread.ok
    assert unread.data["reason"] == "not_read"
    assert path.read_text(encoding="utf-8") == "old line\nand another\n"

    assert read_file("a.txt", start_line=1, end_line=1, runtime=runtime).ok
    incomplete = write_file("a.txt", "new line\n", runtime=runtime)
    assert not incomplete.ok
    assert incomplete.data["reason"] == "incomplete"
    assert path.read_text(encoding="utf-8") == "old line\nand another\n"

    assert read_file("a.txt", runtime=runtime).ok
    written = write_file("a.txt", "new line\n", runtime=runtime)
    assert written.ok
    assert path.read_text(encoding="utf-8") == "new line\n"

    again = write_file("a.txt", "again\n", runtime=runtime)
    assert again.ok
    assert path.read_text(encoding="utf-8") == "again\n"


def test_write_file_rejects_stale_overwrite(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("old line\n", encoding="utf-8", newline="")
    runtime = _runtime(tmp_path)
    assert read_file("a.txt", runtime=runtime).ok
    path.write_text("tampered\n", encoding="utf-8", newline="")

    stale = write_file("a.txt", "new line\n", runtime=runtime)

    assert not stale.ok
    assert stale.data["reason"] == "stale"
    assert path.read_text(encoding="utf-8") == "tampered\n"


def test_file_view_is_shared_across_replaced_runtimes(tmp_path):
    (tmp_path / "a.txt").write_text("old line\n", encoding="utf-8", newline="")
    runtime = _runtime(tmp_path)
    assert read_file(
        "a.txt", runtime=replace(runtime, tool_name="read")
    ).ok
    result = edit_file(
        "a.txt",
        "old line\n",
        "new line\n",
        runtime=replace(runtime, tool_name="edit"),
    )
    assert result.ok


def test_read_file_stubs_identical_unchanged_rereads(tmp_path, monkeypatch):
    (tmp_path / "a.txt").write_text("one\ntwo\n", encoding="utf-8", newline="")
    runtime = _runtime(tmp_path)

    first = read_file("a.txt", runtime=runtime)

    def fail_open(*_args, **_kwargs):
        raise AssertionError("unchanged read_file should not reopen the file")

    monkeypatch.setattr("builtins.open", fail_open)
    second = read_file("a.txt", runtime=runtime)
    monkeypatch.undo()
    ranged = read_file("a.txt", start_line=2, end_line=2, runtime=runtime)

    assert first.ok and first.data["content"] == "1|one\n2|two\n"
    assert "unchanged" not in first.data
    assert second.ok
    assert second.data["unchanged"] is True
    assert second.data["content"] == FILE_UNCHANGED
    assert second.data["end_line"] == 2
    assert ranged.ok and ranged.data["content"] == "2|two\n"
    assert "unchanged" not in ranged.data


def test_edit_file_accepts_complete_view_when_mtime_lies(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("old line\n", encoding="utf-8", newline="")
    runtime = _runtime(tmp_path)
    assert read_file("a.txt", runtime=runtime).ok
    os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 1_000_000))

    result = edit_file("a.txt", "old line\n", "new line\n", runtime=runtime)

    assert result.ok
    assert path.read_text(encoding="utf-8") == "new line\n"


def test_file_view_stores_raw_content_not_numbered_output(tmp_path):
    (tmp_path / "a.txt").write_text("hello\n", encoding="utf-8", newline="")
    runtime = _runtime(tmp_path)
    result = read_file("a.txt", runtime=runtime)
    view = _remembered_file_view(
        runtime, runtime.execution.resolve_path(str(tmp_path / "a.txt"))
    )

    assert result.data["content"] == "1|hello\n"
    assert isinstance(view, FileView)
    assert view.content == "hello\n"
    assert view.origin == "read"
    assert view.is_complete is True


def test_write_and_edit_preserve_existing_file_encoding(tmp_path):
    path = tmp_path / "a.txt"
    path.write_bytes("old line\n".encode("utf-16"))
    runtime = _runtime(tmp_path)
    assert read_file("a.txt", runtime=runtime).ok

    written = write_file("a.txt", "new line\n", runtime=runtime)
    assert written.ok
    assert path.read_bytes()[:2] == b"\xff\xfe"
    assert path.read_text(encoding="utf-16") == "new line\n"

    edited = edit_file("a.txt", "new line\n", "again\n", runtime=runtime)
    assert edited.ok
    assert path.read_bytes()[:2] == b"\xff\xfe"
    assert path.read_text(encoding="utf-16") == "again\n"


def test_write_file_creates_utf8_without_bom(tmp_path):
    runtime = _runtime(tmp_path)
    assert write_file("a.txt", "hello\n", runtime=runtime).ok
    assert (tmp_path / "a.txt").read_bytes() == b"hello\n"


def test_write_and_edit_preserve_utf8_bom(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("old line\n", encoding="utf-8-sig", newline="")
    runtime = _runtime(tmp_path)
    assert read_file("a.txt", runtime=runtime).ok

    assert write_file("a.txt", "new line\n", runtime=runtime).ok
    assert path.read_bytes()[:3] == b"\xef\xbb\xbf"
    assert path.read_text(encoding="utf-8-sig") == "new line\n"

    assert edit_file("a.txt", "new line\n", "again\n", runtime=runtime).ok
    assert path.read_bytes()[:3] == b"\xef\xbb\xbf"
    assert path.read_text(encoding="utf-8-sig") == "again\n"


def test_edit_file_schema_exposes_replace_all():
    assert "replace_all" in edit_file_tool.parameters["properties"]
    assert edit_file_tool.parameters["properties"]["replace_all"]["default"] is False


def test_edit_applies_batched_edits_in_order_or_not_at_all(tmp_path):
    (tmp_path / "a.py").write_text("alpha = 1\nbeta = 2\nbeta = 3\n", encoding="utf-8")
    runtime = _runtime(tmp_path)
    assert read_file("a.py", runtime=runtime).ok

    failed = edit_file("a.py", edits=[
        {"old_text": "alpha = 1", "new_text": "alpha = 10"},
        {"old_text": "missing", "new_text": "x"},
    ], runtime=runtime)
    assert not failed.ok
    assert failed.err.startswith("edits[1]:")
    assert failed.data["edit_index"] == 1
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == "alpha = 1\nbeta = 2\nbeta = 3\n"

    done = edit_file("a.py", edits=[
        {"old_text": "alpha = 1", "new_text": "alpha = 10"},
        {"old_text": "beta", "new_text": "gamma", "replace_all": True},
        # Later edits see earlier results.
        {"old_text": "alpha = 10", "new_text": "alpha = 11"},
    ], runtime=runtime)
    assert done.ok and done.data["replacements"] == 4 and done.data["edits"] == 3
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == "alpha = 11\ngamma = 2\ngamma = 3\n"


def test_edit_rejects_mixed_or_empty_edit_forms(tmp_path):
    (tmp_path / "a.txt").write_text("x\n", encoding="utf-8")
    runtime = _runtime(tmp_path)
    assert read_file("a.txt", runtime=runtime).ok

    assert not edit_file("a.txt", old_text="x", new_text="y", edits=[{"old_text": "x", "new_text": "y"}], runtime=runtime).ok
    assert not edit_file("a.txt", edits=[], runtime=runtime).ok
    assert not edit_file("a.txt", runtime=runtime).ok
    empty = edit_file("a.txt", edits=[{"old_text": "", "new_text": "y"}], runtime=runtime)
    assert not empty.ok and "non-empty" in empty.err


def test_a_match_in_a_very_long_line_returns_only_the_text_around_it(tmp_path):
    line = "x" * 40_000 + "needle" + "y" * 40_000
    (tmp_path / "bundle.js").write_text(line + "\n")
    (tmp_path / "short.py").write_text("find the needle here\n")

    result = grep_files("needle", runtime=_runtime(tmp_path))

    rows = {row["path"]: row for row in result.data["matches"]}
    assert rows["short.py"]["text"] == "find the needle here"
    cut = rows["bundle.js"]
    assert cut["column"] == 40_001
    assert "needle" in cut["text"] and len(cut["text"]) <= 502
    assert cut["text"].startswith("…") and cut["text"].endswith("…")


def test_the_whole_result_has_a_size_limit(tmp_path):
    (tmp_path / "many.txt").write_text(("needle " + "z" * 480 + "\n") * 500)
    result = grep_files("needle", max_results=500, runtime=_runtime(tmp_path))
    assert result.data["truncated"] is True
    assert sum(len(row["text"]) for row in result.data["matches"]) <= 50_000


def _call(runtime, call_id, *shown, tokens=None):
    return replace(runtime, tool_call_id=call_id, last_request=LastRequest(frozenset(shown), tokens))


def test_a_file_is_shown_again_once_its_first_reading_left_the_context(tmp_path):
    (tmp_path / "a.txt").write_text("one\ntwo\n", encoding="utf-8", newline="")
    runtime = _runtime(tmp_path)
    read_file("a.txt", runtime=_call(runtime, "c1"))

    assert read_file("a.txt", runtime=_call(runtime, "c2", "c1")).data["unchanged"] is True
    # Folded or summarized since: "unchanged" would leave the model without the text.
    again = read_file("a.txt", runtime=_call(runtime, "c3", "c2"))
    assert again.data["content"] == "1|one\n2|two\n"
    assert read_file("a.txt", runtime=_call(runtime, "c4", "c3")).data["unchanged"] is True


def test_a_read_is_cut_to_what_the_context_window_can_take(tmp_path):
    text = "".join(f"line {number}\n" for number in range(1, 2_001))
    (tmp_path / "a.txt").write_text(text, encoding="utf-8", newline="")
    (tmp_path / "zh.txt").write_text("字" * 10_000, encoding="utf-8", newline="")
    runtime = _runtime(tmp_path)

    cut = read_file("a.txt", max_chars=1_000_000, runtime=_call(runtime, "c1", tokens=1_000)).data
    assert cut["truncated"] and len(cut["content"]) < 4_500 and "next_start_line" in cut["note"]
    assert cut["next_start_column"] == 1 and cut["next_start_line"] == cut["end_line"] + 1
    assert cut["content"].endswith(f"line {cut['end_line']}\n")
    # The model's own limit needs no explanation.
    assert "note" not in read_file("a.txt", max_chars=100, runtime=_call(runtime, "c2", tokens=1_000)).data
    chinese = read_file("zh.txt", max_chars=1_000_000, runtime=_call(runtime, "c3", tokens=1_000)).data
    assert len(chinese["content"].encode()) < 3_100


def test_lines_asked_for_by_number_are_returned_whole(tmp_path):
    (tmp_path / "a.py").write_text("".join(f"value_{number} = {number}  # {'x' * 60}\n" for number in range(1, 2_001)), encoding="utf-8")
    asked = read_file("a.py", start_line=1_330, end_line=1_680, runtime=_runtime(tmp_path)).data
    assert asked["end_line"] == 1_680 and not asked["truncated"]
    # Without a range the usual size applies, and the cut falls between two lines.
    usual = read_file("a.py", runtime=_runtime(tmp_path)).data
    assert usual["truncated"] and usual["next_start_column"] == 1 and usual["content"].endswith("x\n")
    assert usual["next_start_line"] == usual["end_line"] + 1


def test_a_file_read_part_by_part_counts_as_read_whole(tmp_path):
    text = "".join(f"line {number}\n" for number in range(1, 101))
    (tmp_path / "a.txt").write_text(text, encoding="utf-8", newline="")
    runtime = _runtime(tmp_path)

    first = read_file("a.txt", max_chars=205, runtime=_call(runtime, "c1")).data
    refused = write_file("a.txt", "new\n", runtime=runtime)
    assert refused.data["reason"] == "incomplete"
    second = read_file(
        "a.txt", start_line=first["next_start_line"], start_column=first["next_start_column"], end_line=60,
        runtime=_call(runtime, "c2", "c1"),
    ).data
    assert second["end_line"] == 60
    read_file("a.txt", start_line=61, end_line=100, runtime=_call(runtime, "c3", "c1", "c2"))
    assert write_file("a.txt", "new\n", runtime=runtime).ok


def test_parts_with_a_gap_are_not_the_whole_file(tmp_path):
    (tmp_path / "a.txt").write_text("1\n2\n3\n4\n", encoding="utf-8", newline="")
    runtime = _runtime(tmp_path)
    read_file("a.txt", end_line=1, runtime=runtime)
    read_file("a.txt", start_line=3, runtime=runtime)
    assert write_file("a.txt", "new\n", runtime=runtime).data["reason"] == "incomplete"
