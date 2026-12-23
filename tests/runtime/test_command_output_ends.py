"""A long output shows its beginning and its end; what is left out can still be read."""

import pytest

from wright.application.command.output_log import CommandOutputLog


def _log(tmp_path, data, **options):
    log = CommandOutputLog(tmp_path, "c", **options)
    log.append(data)
    return log


def test_a_short_output_is_whole(tmp_path):
    page = _log(tmp_path, b"one\ntwo\n").read_ends(8)
    assert (page.text, page.next_offset, page.truncated) == ("one\ntwo\n", None, False)


def test_the_summary_at_the_end_of_a_long_output_is_shown(tmp_path):
    data = b"".join(b"line %d\n" % number for number in range(5_000)) + b"2 failed, 40 passed\n"
    log = _log(tmp_path, data)
    page = log.read_ends(8_000)

    assert page.text.startswith("line 0\nline 1\n")
    assert page.text.endswith("line 4999\n2 failed, 40 passed\n")
    assert len(page.text) < 8_200
    assert page.truncated
    # Whole lines on both sides of the note, and nothing lost: the rest starts where the beginning stops.
    before, after = page.text.split("\n[", 1)
    note, after = after.split("]\n", 1)
    assert before.encode() == data[:page.next_offset]
    assert after.startswith("line ")
    assert note == (f"{len(data) - len(before) - len(after)} bytes left out here; "
                    f"shell_output with offset={page.next_offset} reads them")


@pytest.mark.parametrize("limit", range(1, 40))
def test_characters_are_not_split(tmp_path, limit):
    page = _log(tmp_path, ("é漢" * 30).encode()).read_ends(limit)
    assert "\ufffd" not in page.text


def test_a_full_store_is_still_marked(tmp_path):
    page = _log(tmp_path, b"x" * 100, max_bytes=50).read_ends(10)
    assert page.storage_truncated and page.ends


@pytest.mark.parametrize("limit", range(8, 80))
def test_terminal_codes_are_left_out_of_both_ends(tmp_path, limit):
    """Wherever the two cuts fall, no code and no part of one is shown."""
    page = _log(tmp_path, b"\x1b[1;31mab\x1b[0m\x1b]8;;http://x.test\x07cd\x1b]8;;\x07" * 40).read_ends(limit)
    before, after = page.text.split("\n[", 1)
    shown = before + after.split("]\n", 1)[1]
    assert set(shown) <= set("abcd"), shown
