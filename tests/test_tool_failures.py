"""Common tool failures are explained to the person in their language, while the model reads the same words as before."""

from __future__ import annotations

import httpx
import pytest

from tests.runtime_helpers import tool_runtime_for_session
from wright.application.tool_execution.tool_search import unavailable_tool_result
from wright.application.tool_execution.validation import validate_model_call
from wright.common.errors import error_display
from wright.domain.gateway.execution import ExecutionPath
from wright.domain.gateway.runtime_types import FileMetadata
from wright.domain.model.session import Session
from wright.domain.policy.permission.types import (
    InvocationGrant,
    InvocationIdentity,
    NetworkTarget,
)
from wright.infrastructure.runtime import network as network_module
from wright.infrastructure.runtime.network import AuthorizedNetwork
from wright.infrastructure.tools.file import (
    edit_file,
    edit_file_tool,
    glob_files,
    read_file,
    write_file,
)
from wright.infrastructure.tools.file.common import _not_a, _safe_path
from wright.infrastructure.tools.web_fetch import clear_web_fetch_cache, web_fetch
from wright.interfaces.i18n import error_text, set_locale, tool_error_text

URL = "https://example.com/page"


@pytest.fixture
def runtime(tmp_path):
    (tmp_path / "a.txt").write_text("one\ntwo\none\n", encoding="utf-8", newline="")
    return tool_runtime_for_session(Session.create("failures", tmp_path), workspace_dir=tmp_path)


@pytest.fixture(autouse=True)
def _chinese():
    set_locale("zh-CN")


def shown(result):
    assert not result.ok
    return tool_error_text(result.to_dict(), fallback=result.err)


def test_a_path_that_cannot_be_used_says_why(runtime, tmp_path):
    missing = read_file("gone.txt", runtime=runtime)
    assert missing.err == f"Not a file: {(tmp_path / 'gone.txt').resolve()} does not exist."
    assert shown(missing) == "gone.txt 不存在。"
    outside = _safe_path(".", runtime).parent
    assert shown(_not_a("file", outside, FileMetadata("missing"), runtime)) == f"{outside} 不存在。"
    assert shown(read_file(".", runtime=runtime)) == f"{tmp_path.resolve()} 是文件夹，不是文件。"
    assert shown(glob_files(directory="a.txt", runtime=runtime)).endswith("a.txt 是文件，不是文件夹。")


def test_an_edit_that_does_not_fit_says_why(runtime):
    missing = edit_file("a.txt", "three", "3", runtime=runtime)
    assert missing.err.startswith("old_text not found")
    assert shown(missing) == "文件里没有要替换的内容，没有做任何修改。"
    assert "出现了 2 次" in shown(edit_file("a.txt", "one", "1", runtime=runtime))


def test_a_file_that_was_not_read_is_not_overwritten(runtime):
    assert shown(write_file("a.txt", "new", overwrite=False, runtime=runtime)).endswith("已经存在，没有覆盖。")
    unread = write_file("a.txt", "new", runtime=runtime)
    assert unread.err == "read this path first" and shown(unread) == "Agent 要先读取 a.txt，才能修改它。"


def test_a_call_that_cannot_run_says_why():
    wrong = validate_model_call(edit_file_tool, {"old_text": "a", "new_text": "b"})
    assert wrong.err.startswith("InputValidationError: ")
    assert shown(wrong).startswith("Agent 调用 edit 时参数不对，没有执行。（") and "'file'" in shown(wrong)
    assert shown(validate_model_call(edit_file_tool, {"file": "a", "colour": 1})).count("colour") == 1
    assert shown(unavailable_tool_result("paint")) == "Agent 调用了不可用的工具：paint。"


@pytest.mark.parametrize(("answer", "text"), [
    (httpx.Response(404, request=httpx.Request("GET", URL)), "example.com 返回错误 HTTP 404。"),
    (httpx.ConnectError("refused"), "无法连接 example.com。"),
    (httpx.ReadTimeout("slow"), "example.com 没有及时响应。"),
])
def test_a_page_that_cannot_be_fetched_says_why(answer, text, monkeypatch):
    monkeypatch.setattr(network_module, "_RETRY_SECONDS", 0)
    clear_web_fetch_cache()

    def transport(method, url, **options):
        if isinstance(answer, Exception):
            raise answer
        return answer

    grant = InvocationGrant(
        InvocationIdentity("s"), "local", ExecutionPath("local", "/"), frozenset({"network_read"}),
        network_targets=(NetworkTarget(URL, "GET", "network_read"),),
    )
    with pytest.raises(httpx.HTTPError) as failed:
        web_fetch(URL, network=AuthorizedNetwork(grant, transport=transport))
    assert error_display(failed.value)[1]["host"] == "example.com"
    assert error_text(failed.value) == text
