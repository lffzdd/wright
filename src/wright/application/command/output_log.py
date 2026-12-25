"""Bounded output log for one command execution.

The file lives in a directory the command runtime creates and deletes. Callers
read by byte offset. The model never receives the path,
and the text it reads has no terminal codes.
"""

from __future__ import annotations

import os
import re
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from ...domain.gateway.runtime_types import SearchMatch, SearchSkips
from ...utils.line_excerpt import around

DEFAULT_MAX_BYTES = 8 * 1_048_576
# Of a search: how many lines, and how much of each.
_FOUND_LINES = 100
_FOUND_CHARS = 400
# Colors, cursor movement and links: they cost the model tokens and say nothing.
_TERMINAL_CODE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[()][0-9A-Z])")
_TERMINAL_CODE_BYTES = re.compile(_TERMINAL_CODE.pattern.encode())
_LONGEST_CODE = 4_096  # a link carries its address
_UNFINISHED_CODE = re.compile(rb"\x1b(?:\[[0-?]*[ -/]*|\][^\x07\x1b]*\x1b?|[()])?\Z")


@dataclass(frozen=True)
class OutputSlice:
    text: str
    offset: int
    next_offset: int | None
    total_bytes: int
    storage_truncated: bool

    @property
    def truncated(self) -> bool:
        return self.next_offset is not None or self.storage_truncated


@dataclass(frozen=True)
class _Kept:
    """What is stored: all of the output, or its beginning and its end with a hole between them."""

    head: bytes
    tail: bytes
    tail_start: int  # where ``tail`` begins in the whole output
    total: int

    @property
    def lost(self) -> int:
        return self.tail_start - len(self.head)


class CommandOutputLog:
    """Log of one command, at most ``max_bytes`` long.

    Of a longer output the beginning and the end are kept: the first error is often at one,
    the result at the other. The first half of the file is written once; the second half is
    written over again and again. Offsets count the whole output, so they stay valid.
    """

    def __init__(self, directory: Path, command_id: str, *, max_bytes: int = DEFAULT_MAX_BYTES) -> None:
        if max_bytes < 1:
            raise ValueError("max_bytes must be positive")
        self.path = directory / f"{command_id}.log"
        self.max_bytes = max_bytes
        self._head_bytes = max_bytes // 2
        self._total = 0
        self._discarded = False
        self._lock = threading.Lock()
        descriptor = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        os.chmod(self.path, 0o600)

    @property
    def storage_truncated(self) -> bool:
        return self._total > self.max_bytes

    def append(self, data: bytes) -> None:
        if not data:
            return
        with self._lock:
            position = self._total
            self._total += len(data)
            if self._discarded:
                return
            head, ring = self._head_bytes, self.max_bytes - self._head_bytes
            with self.path.open("r+b") as handle:
                if position < head:
                    handle.seek(position)
                    handle.write(data[:head - position])
                    data = data[head - position:]
                    position = head
                if len(data) > ring:
                    position += len(data) - ring
                    data = data[-ring:]
                while data:
                    place = head + (position - head) % ring
                    room = self.max_bytes - place
                    handle.seek(place)
                    handle.write(data[:room])
                    position += len(data[:room])
                    data = data[room:]

    def _kept(self) -> _Kept:
        with self._lock:
            total = self._total
            raw = self.path.read_bytes() if self.path.exists() else b""
        if total <= self.max_bytes:
            return _Kept(raw, b"", len(raw), len(raw))
        size = self._head_bytes
        oldest = size + (total - size) % (self.max_bytes - size)
        head, tail = raw[:size], raw[oldest:] + raw[size:oldest]
        # The hole is widened a little so that it splits no character, code or, if possible, line.
        head = head[:_whole_end(head)]
        line = tail.find(b"\n", 0, min(_LONGEST_CODE, len(tail) // 4)) + 1
        start = line or next((at for at in range(min(4, len(tail))) if tail[at] & 0xC0 != 0x80), 0)
        return _Kept(head, tail[start:], total - len(tail) + start, total)

    def read(self, offset: int, limit: int) -> OutputSlice:
        """One page. A page ends at the hole; one that would begin in it begins after it."""
        if offset < 0 or limit < 0:
            raise ValueError("offset and limit must be >= 0")
        kept = self._kept()
        offset = min(offset, kept.total)
        before = after = ""
        if offset < len(kept.head) or not kept.lost:
            raw, base = kept.head, 0
        else:
            raw, base = kept.tail, kept.tail_start
            if offset < base:
                before = _hole(base - offset)
                offset = base
        start = offset - base
        end = min(len(raw), start + limit)
        end = _code_boundary(raw, start, _utf8_boundary(raw, start, end))
        next_offset: int | None = base + end
        if end >= len(raw):
            next_offset = None
            if base == 0 and kept.lost:
                next_offset, after = kept.tail_start, _hole(kept.lost)
        return OutputSlice(
            text=before + _plain(raw[start:end]) + after,
            offset=offset,
            next_offset=next_offset,
            total_bytes=kept.total,
            storage_truncated=bool(kept.lost),
        )

    def read_ends(self, limit: int) -> OutputSlice:
        """All of a short output; the beginning and the end of a longer one.

        What matters most is often at the end, such as the summary of a test run.
        ``next_offset`` is where the part left out begins.
        """
        kept = self._kept()
        if kept.total <= limit:
            return self.read(0, limit)
        first, last, last_start = kept.head, kept.tail, kept.tail_start
        if not kept.lost:
            last, last_start = first, 0
        head = _first_part(first, limit // 2)
        tail = _last_part(last, limit - limit // 2)
        left_out = last_start + tail - head
        if left_out <= kept.lost:
            next_offset, note = None, _hole(kept.lost)
        else:
            next_offset = head if head < len(first) else last_start
            gone = f", except {kept.lost} in the middle that were not kept" if kept.lost else ""
            note = f"\n[{left_out} bytes left out here; shell_output with pattern finds lines in them, with offset={next_offset} reads them{gone}]\n"
        return OutputSlice(
            text=_plain(first[:head]) + note + _plain(last[tail:]),
            offset=0,
            next_offset=next_offset,
            total_bytes=kept.total,
            storage_truncated=bool(kept.lost),
        )

    def search(
        self, find: Callable[..., Iterable[SearchMatch]], offset: int, limit: int,
    ) -> OutputSlice:
        """The lines from ``offset`` on that ``find`` picks, each after the offset at which it begins."""
        kept = self._kept()
        offsets: list[int] = []
        lines: list[str] = []
        for base, raw in ((0, kept.head), (kept.tail_start, kept.tail)):
            position = base
            for line in raw.split(b"\n") if raw else ():
                if position >= offset:
                    offsets.append(position)
                    lines.append(_plain(line))
                position += len(line) + 1
        shown: list[str] = []
        size, last, next_offset = 0, 0, None
        skips = SearchSkips()
        for match in find("\n".join(lines).encode(), skips=skips):
            if match.line == last or match.line > len(offsets):
                continue
            last = match.line
            entry = f"{offsets[last - 1]}|{around(match.text, match.column, _FOUND_CHARS)}\n"
            if len(shown) == _FOUND_LINES or (shown and size + len(entry) > limit):
                next_offset = offsets[last - 1]
                shown.append(f"[more lines match; go on with offset={next_offset}]\n")
                break
            shown.append(entry)
            size += len(entry)
        if skips.oversized:
            shown.append(f"[{skips.oversized} matching lines are too long to show]\n")
        elif not shown:
            shown.append("[no line matches]\n")
        if kept.lost and offset < kept.tail_start:
            shown.append(f"[{kept.lost} bytes in the middle were not kept, so they were not searched]\n")
        return OutputSlice("".join(shown), offset, next_offset, kept.total, bool(kept.lost))

    def discard(self) -> None:
        with self._lock:
            self._discarded = True
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass


def _hole(size: int) -> str:
    return f"\n[{size} bytes were not kept: the output is too long. Write it to a file to see all of it]\n"


def _first_part(raw: bytes, limit: int) -> int:
    """How much of the beginning to show."""
    if len(raw) <= limit:
        return len(raw)
    end = _utf8_boundary(raw, 0, limit)
    # Whole lines read better, unless a line is so long that it is most of the output.
    end = raw.rfind(b"\n", end - end // 4, end) + 1 or end
    code = _UNFINISHED_CODE.search(raw, 0, end)
    return code.start() if code is not None else end


def _last_part(raw: bytes, limit: int) -> int:
    """Where the end to show begins."""
    if len(raw) <= limit:
        return 0
    start = len(raw) - limit
    while start < len(raw) and raw[start] & 0xC0 == 0x80:
        start += 1
    start = raw.find(b"\n", start, start + limit // 4) + 1 or start
    return _after_code(raw, start)


def _whole_end(raw: bytes) -> int:
    """The end of ``raw`` without a character or terminal code that was cut off."""
    end = len(raw)
    for back in range(1, min(4, end) + 1):
        byte = raw[end - back]
        if byte & 0xC0 != 0x80:
            needed = 1 if byte < 0x80 else 2 if byte < 0xE0 else 3 if byte < 0xF0 else 4
            end -= back if needed > back else 0
            break
    code = _UNFINISHED_CODE.search(raw, 0, end)
    return code.start() if code is not None and code.start() else end


def _plain(raw: bytes) -> str:
    return _TERMINAL_CODE.sub("", raw.decode("utf-8", errors="replace"))


def _utf8_boundary(raw: bytes, start: int, end: int) -> int:
    """Keep ``end`` from splitting a code point when more bytes remain."""
    if end >= len(raw) or end <= start:
        return end
    while end > start and raw[end] & 0xC0 == 0x80:
        end -= 1
    return end


def _code_boundary(raw: bytes, start: int, end: int) -> int:
    """Leave a terminal code that ``end`` would split to the next page, unless it fills this one."""
    if end >= len(raw):
        return end
    code = _UNFINISHED_CODE.search(raw, start, end)
    return code.start() if code is not None and code.start() > start else end


def _after_code(raw: bytes, start: int) -> int:
    """Move ``start`` past a terminal code that it would split."""
    opened = raw.rfind(b"\x1b", max(0, start - _LONGEST_CODE), start)
    # The end of a link is an escape character too; its code began at the one before.
    for begin in (raw.rfind(b"\x1b", max(0, start - _LONGEST_CODE), max(0, opened)), opened):
        code = _TERMINAL_CODE_BYTES.match(raw, begin) if begin >= 0 else None
        if code is not None and code.end() > start:
            return code.end()
    return start


__all__ = ["DEFAULT_MAX_BYTES", "CommandOutputLog", "OutputSlice"]
