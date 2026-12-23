"""What a command printed, as the model reads it."""

import pytest

from wright.application.command.output_log import CommandOutputLog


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
