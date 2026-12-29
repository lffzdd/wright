"""Text and names that are nearly what was asked for."""

from __future__ import annotations

import pytest

from tests.runtime_helpers import posix_only, tool_runtime_for_session
from wright.core.alike_names import alike_names
from wright.core.alike_text import keep_marks
from wright.domain.model.session import Session
from wright.infrastructure.tools.command import execute_command
from wright.infrastructure.tools.file.edit import edit_file
from wright.infrastructure.tools.file.read import read_file
from wright.infrastructure.tools.file.write import write_file


@pytest.fixture
def runtime(tmp_path):
    return tool_runtime_for_session(Session.create("alike", tmp_path), workspace_dir=tmp_path)


def _edit(tmp_path, runtime, before, old, new, **options):
    path = tmp_path / "a.txt"
    path.write_text(before, encoding="utf-8")
    assert read_file("a.txt", runtime=runtime).ok
    result = edit_file("a.txt", old, new, runtime=runtime, **options)
    return result, path.read_text(encoding="utf-8")


@pytest.mark.parametrize("before,old,new,after", [
    ("say “hi” – now\n", 'say "hi" - now', 'say "hi" - later', "say “hi” – later\n"),
    ("it’s here\n", "it's here", "it's there", "it’s there\n"),
    ("a\u00a0b\n", "a b", "a c", "a\u00a0c\n"),
    ("one  \ntwo\t\nthree\n", "one\ntwo\n", "1\n2\n", "1\n2\nthree\n"),
])
def test_an_edit_finds_text_typed_another_way(tmp_path, runtime, before, old, new, after):
    result, now = _edit(tmp_path, runtime, before, old, new)
    assert result.ok and now == after


def test_an_edit_does_not_choose_between_two_places_typed_another_way(tmp_path, runtime):
    before = "“a” x\n“a” y\n"
    result, now = _edit(tmp_path, runtime, before, '"a"', '"b"')
    assert not result.ok and now == before
    result, now = _edit(tmp_path, runtime, before, '"a"', '"b"', replace_all=True)
    assert result.ok and now == "“b” x\n“b” y\n"


def test_an_exact_place_comes_before_one_typed_another_way(tmp_path, runtime):
    result, now = _edit(tmp_path, runtime, '“a”\n"a"\n', '"a"', '"b"')
    assert result.ok and now == '“a”\n"b"\n'


def test_an_edit_says_that_it_was_made_before(tmp_path, runtime):
    result, _ = _edit(tmp_path, runtime, "return compute_the_total(items)\n", "return total(items)", "return compute_the_total(items)")
    assert not result.ok and "in the file already" in result.err


def test_marks_are_kept_only_where_the_text_is_the_same():
    assert keep_marks("“a” and ‘b’", '"a" or "c"') == '“a” or "c"'


def test_names_come_in_the_order_they_are_likely():
    names = ["README.md", "main.ts", "Main.py", "mian.py", "domain.py", "other.txt"]
    assert alike_names(names, "main.py") == ["Main.py", "main.ts", "domain.py"]
    assert alike_names(names, "zzz.py") == [] and alike_names(["ab"], "cd") == []


def test_a_wrong_path_gets_the_likely_one_but_not_from_closed_places(tmp_path, runtime):
    (tmp_path / "src").mkdir()
    (tmp_path / "src/settings.py").write_text("x\n")
    assert "Did you mean src/settings.py?" in read_file("src/setings.py", runtime=runtime).err
    assert "Did you mean src/settings.py?" in read_file("lib/settings.py", runtime=runtime).err
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    (outside / "private.txt").write_text("x\n")
    assert "private.txt" not in read_file(str(outside / "privat.txt"), runtime=runtime).err.replace("privat.txt", "")


def test_reading_says_what_there_is_not(tmp_path, runtime):
    (tmp_path / "two.txt").write_text("a\nb\n")
    (tmp_path / "empty.txt").write_text("")
    (tmp_path / "data.bin").write_bytes(b"\x7fELF\0\0\1")
    (tmp_path / "wide.txt").write_bytes("héllo\n".encode("utf-16"))
    assert "has only 2 lines" in str(read_file("two.txt", start_line=9, runtime=runtime).data)
    assert "is empty" in str(read_file("empty.txt", runtime=runtime).data)
    binary = read_file("data.bin", runtime=runtime)
    assert not binary.ok and "binary" in binary.err
    assert read_file("wide.txt", runtime=runtime).ok


@posix_only
def test_a_file_that_cat_showed_whole_can_be_written(tmp_path, runtime):
    path = tmp_path / "a.txt"
    path.write_text("one\ntwo\n")
    assert not write_file("a.txt", "new\n", runtime=runtime).ok
    assert execute_command("head -1 a.txt", runtime=runtime).ok
    assert not write_file("a.txt", "new\n", runtime=runtime).ok
    assert execute_command("cat a.txt | head -1", runtime=runtime).ok
    assert not write_file("a.txt", "new\n", runtime=runtime).ok
    assert execute_command("cat a.txt", runtime=runtime).ok
    path.write_text("somebody else was here\n")
    assert not write_file("a.txt", "new\n", runtime=runtime).ok
    assert execute_command("cat a.txt", runtime=runtime).ok
    assert write_file("a.txt", "new\n", runtime=runtime).ok and path.read_text() == "new\n"
