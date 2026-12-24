"""A long output shows its beginning and its end; what is left out can still be read."""

import random
import re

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
                    f"shell_output with pattern finds lines in them, with offset={page.next_offset} reads them")


@pytest.mark.parametrize("limit", range(1, 40))
def test_characters_are_not_split(tmp_path, limit):
    page = _log(tmp_path, ("é漢" * 30).encode()).read_ends(limit)
    assert "\ufffd" not in page.text


def test_more_than_fits_the_store_keeps_the_real_end(tmp_path):
    log = CommandOutputLog(tmp_path, "c", max_bytes=2_000)
    for number in range(5_000):
        log.append(b"line %d\n" % number)
    log.append(b"error: the build failed\n")

    page = log.read_ends(400)
    assert page.text.startswith("line 0\n") and page.text.endswith("line 4999\nerror: the build failed\n")
    assert page.storage_truncated and "that were not kept" in page.text
    assert log.path.stat().st_size == 2_000

    everything = log.read_ends(8_000)  # all that is stored fits, so there is nothing to page to
    assert everything.next_offset is None and everything.truncated
    assert "bytes were not kept: the output is too long" in everything.text


def test_pages_step_over_what_was_not_kept(tmp_path):
    log = _log(tmp_path, b"".join(b"line %d\n" % number for number in range(5_000)), max_bytes=2_000)
    first = log.read(0, 5_000)
    assert first.text.startswith("line 0\n") and "were not kept" in first.text
    second = log.read(first.next_offset, 5_000)
    assert second.text.endswith("line 4999\n") and "were not kept" not in second.text
    assert second.next_offset is None
    inside = log.read(10_000, 50)
    assert inside.offset == first.next_offset and "were not kept" in inside.text


@pytest.mark.parametrize("seed", range(60))
def test_whatever_the_sizes_what_is_kept_is_true_to_the_output(tmp_path, seed):
    rng = random.Random(seed)
    log = CommandOutputLog(tmp_path, "c", max_bytes=rng.randint(1, 300))
    whole = b""
    while len(whole) < rng.randint(1, 1_500):
        data = "".join(rng.choice(["a", "漢", "é", "\n", "b", "😀"]) for _ in range(rng.randint(1, 200))).encode()
        log.append(data)
        whole += data
    limit, offset, pages = rng.randint(8, 400), 0, 0
    while offset is not None:
        page = log.read(offset, limit)
        text = re.sub(r"\n\[\d+ bytes were not kept[^]]*\]\n", "", page.text).encode()
        assert whole[page.offset:page.offset + len(text)] == text
        assert page.next_offset is None or page.next_offset > page.offset
        offset, pages = page.next_offset, pages + 1
    assert page.offset + len(text) == len(whole)
    ends = log.read_ends(limit).text
    assert "\ufffd" not in ends
    assert whole.decode().endswith(ends.rsplit("]\n", 1)[-1])


def test_a_discarded_log_does_not_come_back(tmp_path):
    log = _log(tmp_path, b"one")
    log.discard()
    log.append(b"two")  # the reader may still be draining the pipe
    assert not log.path.exists()


@pytest.mark.parametrize("limit", range(8, 80))
def test_terminal_codes_are_left_out_of_both_ends(tmp_path, limit):
    """Wherever the two cuts fall, no code and no part of one is shown."""
    page = _log(tmp_path, b"\x1b[1;31mab\x1b[0m\x1b]8;;http://x.test\x07cd\x1b]8;;\x07" * 40).read_ends(limit)
    before, after = page.text.split("\n[", 1)
    shown = before + after.split("]\n", 1)[1]
    assert set(shown) <= set("abcd"), shown
