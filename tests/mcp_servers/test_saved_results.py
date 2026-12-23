"""What does not fit in a tool result is saved in the session's temporary folder, where the model can read it."""

import base64
import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.mcp_servers.helpers import local, running
from wright.application.agent.context import ContextBuilder, ContextCompactor
from wright.application.composition.capabilities import (
    assemble_tool_capabilities,
    local_permission_service,
)
from wright.application.permission.workflow import AuthorizationWorkflow
from wright.application.tool_execution.dispatch import ToolDispatchService
from wright.core.temp_files import delete_session_temp, session_temp
from wright.domain.model.session import Session
from wright.domain.model.tool import ToolCall
from wright.domain.policy import PermissionResponse
from wright.infrastructure.storage import saved_results
from wright.infrastructure.storage.saved_results import SavedResults
from wright.infrastructure.tools.file.read import read_file_tool
from wright.infrastructure.tools.file.search import grep_tool
from wright.infrastructure.tools.mcp_result import MAX_RESULT_CHARS, to_tool_result


def _text(text):
    return SimpleNamespace(type="text", text=text)


def _blob(data: bytes, mime="application/pdf"):
    return SimpleNamespace(type="resource", resource=SimpleNamespace(
        uri="file:///x", mimeType=mime, blob=base64.b64encode(data).decode()))


def _convert(folder, *blocks, structured=None, error=False, **options):
    raw = SimpleNamespace(content=list(blocks), structuredContent=structured, isError=error)
    return to_tool_result(raw, saved=SavedResults(folder, "s__report") if folder else None, **options)


def _files(folder: Path) -> list[Path]:
    return sorted(folder.glob("mcp-result-*"))


def _dispatcher(tmp_path, tools, asked):
    session = Session.create("mcp", tmp_path)
    permissions = local_permission_service(tmp_path)

    def approve(request):
        asked.append(request.tool_call.name)
        return PermissionResponse("allow_once")

    return ToolDispatchService(
        {tool.name: tool for tool in tools},
        assemble_tool_capabilities(session, None, None, workspace_dir=tmp_path, permissions=permissions),
        permission_workflow=AuthorizationWorkflow(approval_handler=approve),
        session=session,
    )


def test_the_model_finds_and_reads_what_was_cut_without_being_asked_for_permission(tmp_path):
    asked: list[str] = []
    with running(local("s", "--tools", "report")) as manager:
        tools = [*manager.tools(), read_file_tool, grep_tool]
        service = _dispatcher(tmp_path, tools, asked)

        def run(name, **arguments):
            return service.execute([ToolCall(name, arguments, f"c{len(asked)}-{name}")])[0].result

        report = run("mcp__s__report")
        assert report.ok, report.err
        shown = report.data["content"]
        assert "line 0:" in shown and "the vault code is" not in shown and len(shown) < MAX_RESULT_CHARS
        path = report.data["saved_files"][0]
        assert path in shown[:1_000] and path in report.summary
        assert Path(path).parent == session_temp(service.session.session_id)

        found = run("grep", pattern="vault code", path=path)
        assert [match["line"] for match in found.data["matches"]] == [15_001]
        assert "the vault code is 7319" in found.data["matches"][0]["text"]
        # Reading goes on exactly where the beginning that was shown stops.
        line, column = map(int, re.search(r"start_line=(\d+) and start_column=(\d+)", shown).groups())
        page = run("read", file=path, start_line=line, start_column=column, max_chars=1_000)
        following = "".join(part.partition("|")[2] for part in page.data["content"].splitlines(keepends=True))
        whole = Path(path).read_text(encoding="utf-8")
        assert whole.index(following) == saved_results.SHOWN_HEAD_CHARS
        assert asked == ["mcp__s__report"]

        # Another session has no access to it without asking.
        other: list[str] = []
        _dispatcher(tmp_path, tools, other).execute([ToolCall("read", {"file": path}, "x")])
        assert other == ["read"]
    delete_session_temp(service.session.session_id)
    assert not Path(path).exists()


def test_the_place_to_go_on_is_exact_in_one_long_line_and_in_many(tmp_path):
    for text in ("漢é" * 40_000, "abc\r\n漢\n" * 20_000, "x" * 15_999 + "\n" + "y" * 90_000):
        result = _convert(tmp_path, _text(text))
        shown = result.data["content"]
        line, column = map(int, re.search(r"start_line=(\d+) and start_column=(\d+)", shown).groups())
        lines = text.splitlines(keepends=True)
        rest = lines[line - 1][column - 1:] + "".join(lines[line:])
        start = text[:len(text) - len(rest)]
        assert len(start) == saved_results.SHOWN_HEAD_CHARS and start in shown
        assert Path(result.data["saved_files"][0]).read_bytes() == text.encode()


def test_a_result_that_fits_is_not_saved(tmp_path):
    result = _convert(tmp_path, _text("x" * MAX_RESULT_CHARS))
    assert result.data == {"content": "x" * MAX_RESULT_CHARS} and _files(tmp_path) == []


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no mode bits; the folder is in the user's profile")
def test_only_the_owner_can_read_a_saved_file(tmp_path):
    path = Path(_convert(tmp_path, _text("x" * 100_000)).data["saved_files"][0])
    assert path.stat().st_mode & 0o777 == 0o600


def test_credentials_of_the_server_are_not_saved(tmp_path):
    result = _convert(tmp_path, _text("x" * 90_000 + " hunter2-token"), _blob(b"key=hunter2-token"), secrets=("hunter2-token",))
    assert b"hunter2" not in b"".join(path.read_bytes() for path in _files(tmp_path))
    assert "credentials" in result.data["content"]


def test_a_failed_call_keeps_its_whole_message_too(tmp_path):
    result = _convert(tmp_path, _text("E" * 100_000), error=True)
    path = result.data["saved_files"][0]
    assert not result.ok and path in result.err and len(result.err) < 6_000
    assert Path(path).stat().st_size == 100_000


def test_when_saving_fails_the_result_says_so(tmp_path, monkeypatch):
    def full(*_args, **_options):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(saved_results.tempfile, "mkstemp", full)
    for folder in (tmp_path, None):
        result = _convert(folder, _text("x" * 100_000), _blob(b"%PDF-1"))
        assert result.ok and "saved_files" not in result.data
        assert "could not be saved" in result.data["content"] and "characters left out" in result.data["content"]
    assert _files(tmp_path) == []


def test_a_write_that_breaks_off_leaves_no_half_file(tmp_path, monkeypatch):
    def broken(_descriptor):
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(saved_results.os, "fsync", broken)
    assert "could not be saved" in _convert(tmp_path, _text("x" * 100_000)).data["content"]
    assert _files(tmp_path) == []


def test_the_size_of_one_file_and_of_all_files_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(saved_results, "MAX_FILE_BYTES", 100_000)
    monkeypatch.setattr(saved_results, "MAX_FOLDER_BYTES", 250_000)
    kept = tmp_path / "chart.txt"
    kept.write_text("the model's own file")
    cut = _convert(tmp_path, _text("漢" * 90_000))
    path = Path(cut.data["saved_files"][0])
    assert path.stat().st_size <= 100_000 and set(path.read_text(encoding="utf-8")) == {"漢"}
    assert "only the first" in cut.data["content"]
    os.utime(path, (1, 1))
    names = [_convert(tmp_path, _text("x" * 90_000)).data["saved_files"][0] for _ in range(2)]
    assert [str(item) for item in _files(tmp_path)] == sorted(names)  # the oldest made room
    assert kept.exists()
    # One result never pushes out what it has just named.
    many = _convert(tmp_path, *(_blob(bytes([number]) * 90_000) for number in range(4)))
    assert len(many.data["saved_files"]) == 2 and all(Path(item).exists() for item in many.data["saved_files"])
    assert many.data["content"].count("could not be saved") == 2


def test_a_planted_link_is_not_followed(tmp_path):
    """Commands can write to this folder; Wright, outside the sandbox, must not write or delete through it."""
    folder, outside = tmp_path / "folder", tmp_path / "outside"
    folder.mkdir()
    outside.write_text("mine")
    try:
        (folder / "mcp-result-planted.txt").symlink_to(outside)
    except OSError:
        pytest.skip("links need a privilege on this Windows machine")
    _convert(folder, _text("x" * 100_000))
    assert outside.read_text() == "mine"


def test_binary_content_becomes_a_file_the_model_can_open(tmp_path):
    result = _convert(tmp_path, _blob(b"%PDF-1.7 data"), _blob(b"MZ", "application/x-msdownload"),
                      SimpleNamespace(type="audio", data=base64.b64encode(b"RIFF").decode(), mimeType="audio/wav"),
                      SimpleNamespace(type="image", data=base64.b64encode(b"<svg/>").decode(), mimeType="image/svg+xml"))
    paths = [Path(item) for item in result.data["saved_files"]]
    assert [path.suffix for path in paths] == [".pdf", ".bin", ".wav", ".svg"]
    assert [path.read_bytes() for path in paths] == [b"%PDF-1.7 data", b"MZ", b"RIFF", b"<svg/>"]
    assert all(str(path) in result.data["content"] for path in paths)
    broken = _convert(tmp_path, SimpleNamespace(type="audio", data="@@@", mimeType="audio/wav"))
    assert "it is empty" in _convert(tmp_path, _blob(b"")).data["content"]
    assert "not valid base64" in broken.data["content"] and "saved_files" not in broken.data


def test_large_structured_content_is_saved_unless_the_text_already_has_it(tmp_path):
    rows = {"rows": ["x" * 1_000] * 100}
    alone = _convert(tmp_path, structured=rows)
    assert json.loads(Path(alone.data["saved_files"][0]).read_bytes()) == rows
    beside = _convert(tmp_path, _text("100 rows"), structured=rows)
    assert beside.data["content"].startswith("100 rows") and beside.data["saved_files"][0] in beside.data["structured_content_omitted"]
    same = _convert(tmp_path, _text(json.dumps(rows)), structured=rows)
    assert len(same.data["saved_files"]) == 1


def test_a_folded_result_still_names_its_file(tmp_path):
    result = _convert(tmp_path, _text("x" * 100_000))
    session = Session.create("fold", tmp_path)
    for call_id, body in (("a", result.to_model_dict()), ("b", {"ok": True, "data": "y" * 8_000})):
        session.append_message({"role": "assistant", "content": "calling"})
        session.append_message({"role": "tool", "tool_call_id": call_id, "content": json.dumps(body)})
    view = ContextBuilder(ContextCompactor(context_watermark=0.1, keep_recent_tool_results=1)).build(
        session.message_records, tools=[], context_limit=1_000, output_reserve_tokens=0)
    folded = json.loads(view.messages[1]["content"])
    assert folded["folded"] and result.data["saved_files"][0] in folded["data"]
