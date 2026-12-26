"""What a command printed, as the model reads it."""

import pytest

from wright.application.command.output_log import CommandOutputLog
from wright.infrastructure.runtime.local import LocalExecutionBackend


@pytest.fixture
def log(tmp_path):
    return CommandOutputLog(tmp_path, "command")


def test_colors_and_other_terminal_codes_are_left_out(log):
    log.append(b"\x1b[1m\x1b[31mFAIL\x1b[39m\x1b[0m a.test.ts\x1b[K\n\x1b]8;;https://x.test\x07link\x1b]8;;\x1b\\ [1m kept\n")
    page = log.read(0, 1_000)
    assert page.text == "FAIL a.test.ts\nlink [1m kept\n"
    assert page.next_offset is None


@pytest.mark.parametrize("limit", range(5, 30))
def test_pages_never_split_a_code(log, limit):
    log.append("one \x1b[38;5;196mtwo\x1b[0m drei \u00fc\x1b[1mvier\x1b[0m".encode())
    text, offset = "", 0
    while offset is not None:
        page = log.read(offset, limit)
        assert page.next_offset is None or page.next_offset > offset
        text, offset = text + page.text, page.next_offset
    if limit >= 11:  # the longest code fits on a page
        assert text == "one two drei \u00fcvier"


def test_a_lone_escape_does_not_stop_reading(log):
    log.append(b"\x1b[" + b"1;" * 50)
    offset, pages = 0, 0
    while offset is not None:
        offset, pages = log.read(offset, 10).next_offset, pages + 1
    assert pages < 20


@pytest.fixture
def find(tmp_path):
    backend = LocalExecutionBackend(tmp_path, lambda: tmp_path)
    return lambda pattern: lambda text, skips: backend.search_text(text, pattern, skips=skips)


def test_a_search_finds_a_line_in_the_middle_and_where_it_is(log, find):
    log.append("".join(f"[{number}] ok\n" for number in range(60_000)).encode())
    log.append(b"\x1b[31mERROR\x1b[0m: link.c:88\x00\n" + b"fine\n" * 50_000)
    page = log.search(find("^error: .*:88"), 0, 8_000)
    offset, _, line = page.text.partition("|")
    assert line.startswith("ERROR: link.c:88") and page.next_offset is None
    assert log.read(int(offset), 60).text.startswith("ERROR: link.c:88")
    assert log.search(find("nothing like it"), 0, 8_000).text == "[no line matches]\n"


def test_a_long_search_goes_on_where_it_stopped(log, find):
    log.append("".join(f"error {number}\n" for number in range(250)).encode())
    seen, offset = [], 0
    while offset is not None:
        page = log.search(find("error"), offset, 8_000)
        seen += [line.partition("|")[2] for line in page.text.splitlines() if "|" in line]
        offset = page.next_offset
    assert seen == [f"error {number}" for number in range(250)]


def test_a_search_covers_both_ends_and_says_what_was_not_kept(tmp_path, find):
    log = CommandOutputLog(tmp_path, "short", max_bytes=2_000)
    log.append(b"error first\n" + b"x" * 99 + b"\n" + b"filler\n" * 1_000 + b"error last\n")
    text = log.search(find("error"), 0, 8_000).text
    first, last, note = text.splitlines()
    assert first == "0|error first" and last.endswith("|error last") and "not searched" in note
    assert log.read(int(last.partition("|")[0]), 100).text == "error last\n"


def test_a_pattern_that_is_no_regular_expression_is_an_error(log, find):
    log.append(b"text\n")
    with pytest.raises(ValueError, match=r"(?i)regex|unclosed|unterminated"):
        log.search(find("("), 0, 100)


def test_a_match_in_a_line_too_long_to_show_is_not_called_no_match(log, find):
    log.append(b"x" * 3_000_000 + b"error\n")
    text = log.search(find("error"), 0, 8_000).text
    assert "no line matches" not in text and len(text) < 1_000


def test_a_pattern_may_ask_for_the_lines_that_do_not_say_something(log, find):
    log.append(b"case 1 ok\ncase 2 BROKEN\ncase 3 ok\n")
    assert log.search(find(r"^case (?!\d+ ok$)"), 0, 8_000).text == "10|case 2 BROKEN\n"
