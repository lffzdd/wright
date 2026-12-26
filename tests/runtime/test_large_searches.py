"""Searches of large or awkward trees: they end in time, keep what they found and say what is missing."""

import json
import os
import shutil
import sys
import threading
import time
from pathlib import Path

import pytest

import wright.infrastructure.runtime.local as local
from tests.runtime_helpers import posix_only, tool_runtime_for_session
from wright.domain.model.session import Session
from wright.infrastructure.tools.file import (
    glob_files,
    grep_files,
    list_directory,
    read_file,
)
from wright.infrastructure.tools.file import read as read_module
from wright.infrastructure.tools.file import search as search_module

not_root = pytest.mark.skipif(
    os.name == "nt" or getattr(os, "geteuid", lambda: 0)() == 0, reason="needs files this account cannot read",
)


@pytest.fixture
def runtime(tmp_path):
    return tool_runtime_for_session(Session.create("search", tmp_path), workspace_dir=tmp_path)


@pytest.fixture(params=["rg", "stand-in"])
def engine(request, monkeypatch):
    """Every search here with ripgrep and without it. Gives the processes that were started."""
    if request.param == "rg" and shutil.which("rg") is None:
        pytest.skip("needs ripgrep")
    started, spawn = [], local._spawn_search

    def start(argv):
        if request.param != "rg" and argv[0] == "rg":
            raise FileNotFoundError("rg")
        started.append(spawn(argv))
        return started[-1]

    monkeypatch.setattr(local, "_spawn_search", start)
    return started


def _slow_after_one_match(monkeypatch, path):
    """The content search finds one match and then goes on for ever."""
    event = {"type": "match", "data": {
        "path": {"text": str(path)}, "lines": {"text": "needle\n"}, "line_number": 1, "submatches": [{"start": 0}],
    }}
    script = f"import sys, time\nprint({json.dumps(json.dumps(event))}, flush=True)\ntime.sleep(60)\n"
    spawn, started = local._spawn_search, []

    def start(argv):
        if "--files" in argv:
            return spawn([sys.executable, "-I", str(Path(local.__file__).with_name("rg_fallback.py")), *argv[1:]])
        started.append(spawn([sys.executable, "-c", script]))
        return started[-1]

    monkeypatch.setattr(local, "_start_rg", start)
    return started


def test_a_grep_out_of_time_returns_what_it_found(tmp_path, runtime, monkeypatch):
    (tmp_path / "a.txt").write_text("needle\n")
    started = _slow_after_one_match(monkeypatch, tmp_path / "a.txt")
    monkeypatch.setattr(search_module, "SEARCH_SECONDS", 1.5)
    result = grep_files("needle", runtime=runtime)
    assert result.ok
    assert [match["path"] for match in result.data["matches"]] == ["a.txt"]
    assert result.data["truncated"] is True and result.data["incomplete"] is True
    assert "not finished" in result.data["note"] and "path" in result.data["note"] and "glob" in result.data["note"]
    assert started and all(process.poll() is not None for process in started)


def test_a_grep_out_of_time_without_a_match_does_not_look_like_no_match(tmp_path, runtime, monkeypatch):
    (tmp_path / "a.txt").write_text("needle\n")
    monkeypatch.setattr(search_module, "SEARCH_SECONDS", 0)
    result = grep_files("needle", runtime=runtime)
    assert result.ok and result.data["matches"] == []
    assert result.data["incomplete"] is True and "not finished" in result.data["note"]


@pytest.mark.parametrize("search", [
    lambda runtime: grep_files("needle", runtime=runtime), lambda runtime: glob_files("**/*.txt", runtime=runtime),
    lambda runtime: list_directory(runtime=runtime),
], ids=["grep", "glob", "ls"])
def test_a_finished_search_has_no_note(tmp_path, runtime, search):
    (tmp_path / "a.txt").write_text("needle\n")
    result = search(runtime)
    assert result.ok and result.data["truncated"] is False
    assert not {"note", "incomplete"} & set(result.data)


def test_a_grep_that_reached_its_limit_names_the_other_files(tmp_path, runtime, engine):
    for number in range(5):
        (tmp_path / f"{number}.txt").write_text("needle\n")
    result = grep_files("needle", max_results=2, runtime=runtime)
    assert len(result.data["matches"]) == 2 and result.data["truncated"] is True
    said, _, rest = result.data["note"].partition("\n")
    assert said == "Only the first 2 matches are shown. More lines match in:"
    shown = {match["path"] for match in result.data["matches"]}
    assert {line.removesuffix(": 1") for line in rest.split("\n")} == {f"{number}.txt" for number in range(5)} - shown


def test_a_grep_that_shows_the_last_match_there_is_was_not_cut(tmp_path, runtime, engine):
    (tmp_path / "a.txt").write_text("needle\nneedle\n")
    result = grep_files("needle", max_results=2, runtime=runtime)
    assert result.data["truncated"] is False and "note" not in result.data


def test_many_other_files_are_summed_up_by_folder(tmp_path, runtime, engine, monkeypatch):
    monkeypatch.setattr(search_module, "REST_SECONDS", 60)  # a slow computer may need longer than a person should wait
    for folder in ("one", "two"):
        (tmp_path / folder).mkdir()
        for number in range(100):
            (tmp_path / folder / f"a_name_that_takes_some_room_{number}.txt").write_text("needle\n")
    note = grep_files("needle", max_results=1, runtime=runtime).data["note"]
    assert "in 100 files" in note and "in 99 files" in note and len(note) < 300


def test_looking_for_the_other_files_does_not_take_long(tmp_path, runtime, engine, monkeypatch):
    monkeypatch.setattr(search_module, "REST_SECONDS", 0)
    for number in range(5):
        (tmp_path / f"{number}.txt").write_text("needle\n")
    result = grep_files("needle", max_results=2, runtime=runtime)
    assert len(result.data["matches"]) == 2 and "incomplete" not in result.data
    assert "there may be more than what is listed" in result.data["note"]


def test_a_grep_with_too_much_text_says_so(tmp_path, runtime, engine, monkeypatch):
    monkeypatch.setattr(search_module, "MAX_GREP_CHARS", 1_000)
    (tmp_path / "a.txt").write_text(("needle " + "x" * 300 + "\n") * 20)
    result = grep_files("needle", runtime=runtime)
    assert 0 < len(result.data["matches"]) < 20
    assert result.data["note"].endswith(f"a.txt: {20 - len(result.data['matches'])}")


@not_root
def test_files_that_cannot_be_read_do_not_end_a_grep(tmp_path, runtime, engine):
    (tmp_path / "a.txt").write_text("needle\n")
    (tmp_path / "locked.txt").write_text("needle\n")
    (tmp_path / "folder").mkdir()
    (tmp_path / "folder/b.txt").write_text("needle\n")
    (tmp_path / "locked.txt").chmod(0)
    (tmp_path / "folder").chmod(0)
    try:
        found = grep_files("needle", runtime=runtime)
        nothing = grep_files("something else", runtime=runtime)
        alone = grep_files("needle", path="locked.txt", runtime=runtime)
    finally:
        (tmp_path / "folder").chmod(0o700)
    assert found.ok, found.err
    assert [match["path"] for match in found.data["matches"]] == ["a.txt"]
    assert "2 files or folders could not be read" in found.data["note"]
    assert nothing.ok and nothing.data["matches"] == [] and "could not be read" in nothing.data["note"]
    assert "could not be read" in alone.data["note"]


def test_files_that_vanish_do_not_end_a_grep(tmp_path, runtime, engine, monkeypatch):
    for name in ("a.txt", "gone.txt"):
        (tmp_path / name).write_text("needle\n")
    start = local._start_rg

    def remove_first(argv):
        if "--files" not in argv:
            (tmp_path / "gone.txt").unlink(missing_ok=True)
        return start(argv)

    monkeypatch.setattr(local, "_start_rg", remove_first)
    result = grep_files("needle", runtime=runtime)
    assert result.ok, result.err
    assert [match["path"] for match in result.data["matches"]] == ["a.txt"]
    assert "note" not in result.data


def test_a_search_in_many_steps_reads_every_file_once(tmp_path, runtime, engine, monkeypatch):
    for number in range(40):
        (tmp_path / f"{number:02}.txt").write_text("needle\n")
    monkeypatch.setattr(local, "_FIRST_BATCH", 3)
    monkeypatch.setattr(local, "_BATCH_CHARS", 10 * (len(str(tmp_path)) + 10))
    result = grep_files("needle", runtime=runtime)
    assert sorted(match["path"] for match in result.data["matches"]) == [f"{number:02}.txt" for number in range(40)]
    assert len(engine) >= 5  # the list of files, and more than one group of them


def test_a_rejected_pattern_or_filter_is_still_an_error(tmp_path, runtime, engine):
    (tmp_path / "a.txt").write_text("needle\n")
    assert not grep_files("(", runtime=runtime).ok


@pytest.mark.skipif(shutil.which("rg") is None, reason="needs ripgrep")
def test_a_filter_ripgrep_rejects_is_an_error(tmp_path, runtime):
    (tmp_path / "a.txt").write_text("needle\n")
    result = grep_files("needle", glob="[", runtime=runtime)
    assert not result.ok and "glob" in result.err


def test_matches_in_binary_files_are_not_shown(tmp_path, runtime, engine):
    (tmp_path / "a.txt").write_text("needle\n")
    (tmp_path / "blob.bin").write_bytes(b"\0\1needle\n" * 100)
    result = grep_files("needle", runtime=runtime)
    assert [match["path"] for match in result.data["matches"]] == ["a.txt"]


@pytest.mark.skipif(shutil.which("rg") is None, reason="the stand-in does not look into binary files")
def test_a_binary_file_that_matches_is_mentioned(tmp_path, runtime):
    (tmp_path / "blob.bin").write_bytes(b"\0\1needle\n" * 100)
    (tmp_path / "wide.txt").write_bytes("a needle\n".encode("utf-16"))
    result = grep_files("needle", runtime=runtime)
    assert [match["path"] for match in result.data["matches"]] == ["wide.txt"]
    assert "1 binary file" in result.data["note"]


def test_a_line_that_is_not_utf8_is_shown(tmp_path, runtime, engine):
    (tmp_path / "latin.txt").write_bytes("café needle\n".encode("latin-1"))
    match, = grep_files("needle", runtime=runtime).data["matches"]
    assert match["text"] == "caf\ufffd needle" and match["column"] == 6


def test_output_and_time_stay_bounded_for_very_long_lines(tmp_path, runtime, engine):
    (tmp_path / "min.js").write_text("function a(b){return needle(b)};" * 100_000)  # 3 MB in one line
    began = time.monotonic()
    result = grep_files(".", max_results=2000, runtime=runtime)
    assert result.ok and result.data["matches"], result.err
    assert len(json.dumps(result.data)) < 200_000
    assert [match["column"] for match in result.data["matches"][:3]] == [1, 2, 3]
    assert time.monotonic() - began < 15


@pytest.mark.skipif(shutil.which("rg") is None, reason="needs ripgrep")
def test_an_event_too_large_to_keep_is_cut_or_counted(tmp_path, runtime, monkeypatch):
    (tmp_path / "min.js").write_text("ab" * 5_000)
    monkeypatch.setattr(local, "_MAX_EVENT_BYTES", 100_000)
    cut = grep_files("a", runtime=runtime)
    assert [match["column"] for match in cut.data["matches"][:3]] == [1, 3, 5]
    monkeypatch.setattr(local, "_MAX_EVENT_BYTES", 5_000)
    counted = grep_files("a", runtime=runtime)
    assert counted.ok and counted.data["matches"] == []
    assert "1 matching line" in counted.data["note"]


@pytest.mark.parametrize("without_end", ["files", "content"])
def test_cancelling_a_grep_ends_it_and_its_process(tmp_path, monkeypatch, without_end):
    (tmp_path / "a.txt").write_text("x\n")
    cancelled, spawn, started = threading.Event(), local._spawn_search, []

    def start(argv):
        endless = ("--files" in argv) == (without_end == "files")
        code = "import time; time.sleep(60)" if endless else f"import sys; sys.stdout.write({str(tmp_path / 'a.txt')!r} + chr(0))"
        started.append(spawn([sys.executable, "-c", code]))
        return started[-1]

    monkeypatch.setattr(local, "_start_rg", start)
    runtime = tool_runtime_for_session(
        Session.create("cancel", tmp_path), workspace_dir=tmp_path, cancellation_check=cancelled.is_set,
    )
    threading.Timer(0.5, cancelled.set).start()
    began = time.monotonic()
    result = grep_files("needle", runtime=runtime)
    assert not result.ok and "cancelled" in result.err
    assert time.monotonic() - began < 5
    assert started and all(process.poll() is not None for process in started)


def test_cancelling_a_glob_without_results_ends_it(tmp_path, monkeypatch):
    for number in range(20):
        (tmp_path / f"d{number}").mkdir()
    looks = []
    runtime = tool_runtime_for_session(
        Session.create("cancel", tmp_path), workspace_dir=tmp_path,
        cancellation_check=lambda: looks.append(1) or len(looks) > 5,
    )
    result = glob_files("**/nothing", runtime=runtime)
    assert not result.ok and "cancelled" in result.err
    assert len(looks) < 15


def test_a_glob_out_of_time_returns_what_it_found(tmp_path, runtime, monkeypatch):
    for number in range(20):
        (tmp_path / f"d{number:02}").mkdir()
        (tmp_path / f"d{number:02}/a.txt").write_text("x")
    clock, scan = [time.monotonic()], os.scandir
    monkeypatch.setattr(search_module, "SEARCH_SECONDS", 60)
    monkeypatch.setattr(local.time, "monotonic", lambda: clock[0])

    def slow(path):
        clock[0] += 10
        return scan(path)

    monkeypatch.setattr(local.os, "scandir", slow)
    result = glob_files("**/*.txt", runtime=runtime)
    monkeypatch.undo()
    assert result.ok, result.err
    assert 0 < len(result.data["matches"]) < 20
    assert result.data["incomplete"] is True and "not finished" in result.data["note"]


def test_cut_globs_and_listings_say_how_many_there_were(tmp_path, runtime):
    (tmp_path / "many").mkdir()
    for number in range(30):
        (tmp_path / f"many/{number:02}.txt").write_text("x")
    found = glob_files("many/*.txt", max_results=5, runtime=runtime)
    assert [match["path"] for match in found.data["matches"]] == [f"many/{number:02}.txt" for number in range(5)]
    assert found.data["truncated"] is True and "30 paths match; only the first 5 are listed" in found.data["note"]
    listed = list_directory("many", max_entries=5, runtime=runtime)
    assert len(listed.data["entries"]) == 5 and "30 entries; only the first 5 are listed" in listed.data["note"]


@not_root
def test_a_folder_that_cannot_be_read(tmp_path, runtime):
    (tmp_path / "a.txt").write_text("x")
    (tmp_path / "folder").mkdir()
    (tmp_path / "folder").chmod(0)
    try:
        found = glob_files("**/*.txt", runtime=runtime)
        listed = list_directory("folder", runtime=runtime)
    finally:
        (tmp_path / "folder").chmod(0o700)
    assert [match["path"] for match in found.data["matches"]] == ["a.txt"]
    assert "1 file or folder could not be read" in found.data["note"]
    assert not listed.ok  # not an empty folder


@posix_only
def test_glob_finds_what_pathlib_finds(tmp_path):
    root = tmp_path.resolve() / "project"
    for name in ("a.py", "b.txt", "src/a.py", "src/deep/a.py", "src/deep/B.PY", "src/[x].py", ".git/config",
                 "src/.hidden/a.py", "node_modules/lib/a.py", "src/deep/deeper/c.txt"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("x")
    (root / "link").symlink_to(root / "src")
    (root / "src/loop").symlink_to(root)
    (root / "src/file").symlink_to(root / "a.py")
    backend = local.LocalExecutionBackend(root, lambda: root)
    for pattern in ("*", "**/*", "**/*.py", "*.py", "a.py", "**/a.py", "src/*", "src/**/*", "*/a.py", "**/deep/*", "link/*.py",
                    "**/deep/**/*.txt", "**/**/*.py", "./src/*.py", "src/", "*/", "src/[[]x].py", "[ab].*", "**/?.py", "nothing",
                    "a.py/x", "**/src/**/deep/*"):
        found = [path.value for path in backend.find_paths(backend.resolve_path("."), pattern)]
        assert len(found) == len(set(found)), pattern
        # Python 3.10 overlooks the slash at the end, which asks for folders only.
        expected = {str(path) for path in root.glob(pattern) if path.is_dir() or not pattern.endswith("/")}
        assert set(found) == expected, pattern
        visible = {path.value for path in backend.find_paths(backend.resolve_path("."), pattern, include_hidden=False)}
        assert visible == {path for path in found if "/." not in path[len(str(root)):]}, pattern
    # Python versions disagree on this one: everything below the folder.
    everything = {path.value for path in backend.find_paths(backend.resolve_path("."), "src/**")}
    assert everything == {path.value for path in backend.find_paths(backend.resolve_path("."), "src/**/*")}


@pytest.mark.parametrize(("pattern", "expected"), [
    ("**/*.{ts,tsx}", {"src/a.ts", "src/b.tsx", "src/deep/c.ts"}),
    ("{src,docs}/*.{ts,md}", {"src/a.ts", "docs/d.md"}),
    ("{docs,src/deep}/*", {"docs/d.md", "src/deep/c.ts"}),
    ("src/{a,{b,none}}.ts{,x}", {"src/a.ts", "src/b.tsx"}),
    ("{src,src/deep,sr[c]}/", {"src", "src/deep"}),
    ("{src/,docs/d.md}", {"src", "docs/d.md"}),
    ("src/{a.ts,a.ts,*.ts}", {"src/a.ts"}),
    ("{src,**}/a.ts", {"src/a.ts"}),
    ("odd/{x}.txt", {"odd/{x}.txt"}),  # no comma: the name itself
    ("odd/[{]x[}].txt", {"odd/{x}.txt"}),
    ("odd/{y", {"odd/{y"}),
])
def test_glob_takes_choices_in_braces(tmp_path, pattern, expected):
    for name in ("src/a.ts", "src/b.tsx", "src/deep/c.ts", "src/e.py", "docs/d.md", "odd/{x}.txt", "odd/{y"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x")
    backend = local.LocalExecutionBackend(tmp_path, lambda: tmp_path)
    root = backend.resolve_path(".")
    found = [os.path.relpath(path.value, root.value).replace(os.sep, "/") for path in backend.find_paths(root, pattern)]
    assert len(found) == len(set(found))
    assert set(found) == expected


@pytest.mark.parametrize("pattern", ["{a,b}" * 7, "{src,..}/x", "{.,x}./x", "{/etc,src}/*"])
def test_braces_do_not_get_a_glob_out_of_its_folder_or_out_of_hand(tmp_path, runtime, pattern):
    result = glob_files(pattern, runtime=runtime)
    assert not result.ok
    assert "pattern" in result.err


@pytest.fixture
def huge(tmp_path, monkeypatch):
    """A file above the size that is loaded whole, read in pieces that end inside of lines."""
    monkeypatch.setattr(read_module, "MAX_TEXT_BYTES", 1000)
    monkeypatch.setattr(local, "_LINE_PIECE", 37)
    path = tmp_path / "huge.log"
    path.write_text("".join(f"第 {number} 行\n" for number in range(1, 2001)), encoding="utf-8")
    return path


def test_lines_of_a_file_too_large_to_load_are_read_from_disk(huge, runtime):
    shown = read_file("huge.log", start_line=1234, end_line=1236, runtime=runtime).data
    assert shown["content"] == "1234|第 1234 行\n1235|第 1235 行\n1236|第 1236 行\n"
    assert (shown["end_line"], shown["truncated"]) == (1236, False)
    first = read_file("huge.log", max_chars=20, runtime=runtime).data
    assert first["truncated"] and first["content"].startswith("1|第 1 行\n")
    on = read_file("huge.log", start_line=first["next_start_line"], start_column=first["next_start_column"], end_line=4, runtime=runtime).data
    assert (first["next_start_line"], first["next_start_column"], on["content"]) == (4, 3, "4|4 行\n")
    assert read_file("huge.log", start_line=2000, runtime=runtime).data["content"] == "2000|第 2000 行\n"
    assert read_file("huge.log", start_line=3000, runtime=runtime).data["content"] == ""


def test_a_huge_file_in_utf16_is_refused_with_a_way_on(tmp_path, runtime, monkeypatch):
    monkeypatch.setattr(read_module, "MAX_TEXT_BYTES", 1000)
    (tmp_path / "huge.log").write_text("line\n" * 1000, encoding="utf-16")
    result = read_file("huge.log", runtime=runtime)
    assert not result.ok and "iconv" in result.err


def test_line_numbers_are_those_of_grep_whatever_else_separates_text(tmp_path, runtime):
    (tmp_path / "a.c").write_text("one\n\ftwo\x0b\u2028still two\nthree\ntarget\n", encoding="utf-8")
    found = grep_files("target", runtime=runtime).data["matches"]
    assert found[0]["line"] == 4
    assert read_file("a.c", start_line=4, end_line=4, runtime=runtime).data["content"] == "4|target\n"
