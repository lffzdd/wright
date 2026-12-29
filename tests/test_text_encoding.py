"""Files that are not UTF-8: recognised, shown as they read, and written back in their own encoding."""

from __future__ import annotations

import pytest

from tests.runtime_helpers import tool_runtime_for_session
from wright.core.text_encoding import SAMPLE_BYTES, text_encoding
from wright.domain.model.session import Session
from wright.infrastructure.tools.file import edit_file, read_file, write_file


@pytest.mark.parametrize(("encoding", "texts"), [
    ("gb18030", ["标题：测试\r\n价格：10元\r\n", "# 配置文件\nname=老王\n", "// 初始化数据库连接\nint a;", "中文", "用户登录失败，请重试。错误码：%d"]),
    ("big5", ["標題：測試\n價格：10元\n", "使用者登入失敗，請重試。", "設定檔案說明"]),
    ("cp932", ["これはテストです。\n設定ファイル", "ユーザー名を入力してください", "// 初期化する"]),
    ("cp949", ["제목: 테스트\n가격: 10원", "사용자 로그인 실패. 다시 시도하십시오.", "설정 파일"]),
    ("cp1252", ["café", "Français: été, élève, où", "Müller größer Straße", "“quoted” – text", "copyright © 2020 Nuñez"]),
])
def test_older_encodings_are_recognised_even_in_short_files(encoding, texts):
    for text in texts:
        data = text.encode(encoding)
        assert data.decode(text_encoding(data)) == text
        # The same words in UTF-8 are never taken for anything else.
        assert text_encoding(text.encode()) == "utf-8"


def test_what_is_no_text_stays_utf8():
    assert text_encoding(bytes(range(128, 256)) * 3) == "utf-8"
    assert text_encoding(b"\x89PNG\r\n\x1a\nabc\xff\x00") == "utf-8"
    assert text_encoding(b"") == "utf-8"


def test_a_character_cut_off_at_the_end_of_the_sample_does_not_matter():
    data = ("a" + "字" * SAMPLE_BYTES).encode()[:SAMPLE_BYTES]
    assert text_encoding(data) == "utf-8"


@pytest.fixture
def runtime(tmp_path):
    return tool_runtime_for_session(Session.create("encodings", tmp_path), workspace_dir=tmp_path)


def test_a_gbk_file_is_read_edited_and_overwritten_as_gbk(tmp_path, runtime):
    path = tmp_path / "说明.txt"
    path.write_bytes("标题：测试\r\n价格：10元\r\n".encode("gbk"))

    shown = read_file("说明.txt", runtime=runtime).data
    assert "价格：10元" in shown["content"] and shown["encoding"] == "gb18030"
    assert edit_file("说明.txt", "价格：10元", "价格：25元", runtime=runtime).ok
    assert path.read_bytes() == "标题：测试\r\n价格：25元\r\n".encode("gbk")
    assert write_file("说明.txt", "全新的内容\n", runtime=runtime).ok
    assert path.read_bytes() == "全新的内容\r\n".encode("gbk")


def test_a_character_the_encoding_lacks_is_refused_and_the_file_kept(tmp_path, runtime):
    path = tmp_path / "menu.txt"
    path.write_bytes("café au lait\n".encode("cp1252"))
    read_file("menu.txt", runtime=runtime)
    refused = edit_file("menu.txt", "lait", "茶", runtime=runtime)
    assert not refused.ok and "cp1252" in refused.err and "茶" in refused.err
    assert path.read_bytes() == "café au lait\n".encode("cp1252")


def test_a_file_with_windows_line_ends_keeps_them(tmp_path, runtime):
    path = tmp_path / "a.txt"
    path.write_bytes(b"one\r\ntwo\r\nthree\r\n")
    read_file("a.txt", runtime=runtime)
    assert edit_file("a.txt", "one\ntwo\n", "ONE\nTWO\nmore\n", runtime=runtime).ok
    assert path.read_bytes() == b"ONE\r\nTWO\r\nmore\r\nthree\r\n"
    assert edit_file("a.txt", "more\r\n", "", runtime=runtime).ok
    assert write_file("a.txt", "x\ny\r\n", runtime=runtime).ok
    assert path.read_bytes() == b"x\r\ny\r\n"


def test_a_file_with_both_kinds_of_line_ends_is_taken_as_it_is(tmp_path, runtime):
    path = tmp_path / "a.txt"
    path.write_bytes(b"one\r\ntwo\nthree\n")
    read_file("a.txt", runtime=runtime)
    assert edit_file("a.txt", "two\nthree\n", "2\n3\n", runtime=runtime).ok
    assert path.read_bytes() == b"one\r\n2\n3\n"


@pytest.mark.parametrize("old", ["2|two\n", "two\n3|three", "2|two"])
def test_line_numbers_copied_from_read_are_named_as_the_cause(tmp_path, old):
    path = tmp_path / "w.txt"
    path.write_text("one\ntwo\nthree\n")
    runtime = tool_runtime_for_session(Session.create("w", tmp_path), workspace_dir=tmp_path)
    failed = edit_file("w.txt", old, "2|half", runtime=runtime)
    assert not failed.ok and "leave them out" in failed.err
    assert path.read_text() == "one\ntwo\nthree\n"
