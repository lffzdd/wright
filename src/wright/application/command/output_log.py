"""Bounded output log for one command execution.

The file lives in a directory the command runtime creates and deletes. Callers
read by byte offset. The model never receives the path,
and the text it reads has no terminal codes.
"""

from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MAX_BYTES = 1_048_576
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
    stored_bytes: int
    storage_truncated: bool
    # The text also holds the end of the output; ``next_offset`` is where the part left out begins.
    ends: bool = False

    @property
    def truncated(self) -> bool:
        return self.next_offset is not None or self.storage_truncated


class CommandOutputLog:
    """Append-only log capped at ``max_bytes``. The retained prefix stays readable."""

    def __init__(self, directory: Path, command_id: str, *, max_bytes: int = DEFAULT_MAX_BYTES) -> None:
        if max_bytes < 1:
            raise ValueError("max_bytes must be positive")
        self.path = directory / f"{command_id}.log"
        self.max_bytes = max_bytes
        self._size = 0
        self.storage_truncated = False
        self._lock = threading.Lock()
        descriptor = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        os.chmod(self.path, 0o600)

    def append(self, data: bytes) -> None:
        if not data:
            return
        with self._lock:
            if self.storage_truncated or self._size >= self.max_bytes:
                self.storage_truncated = True
                return
            room = self.max_bytes - self._size
            chunk = data[:room]
            with self.path.open("ab") as handle:
                handle.write(chunk)
            self._size += len(chunk)
            if len(chunk) < len(data):
                self.storage_truncated = True

    def read(self, offset: int, limit: int) -> OutputSlice:
        if offset < 0 or limit < 0:
            raise ValueError("offset and limit must be >= 0")
        with self._lock:
            stored = self._size
            truncated = self.storage_truncated
            raw = self.path.read_bytes() if self.path.exists() else b""
        if offset > stored:
            offset = stored
        end = min(stored, offset + limit)
        end = _code_boundary(raw, offset, _utf8_boundary(raw, offset, end))
        chunk = raw[offset:end]
        next_offset = None if end >= stored else end
        return OutputSlice(
            text=_plain(chunk),
            offset=offset,
            next_offset=next_offset,
            stored_bytes=stored,
            storage_truncated=truncated,
        )

    def read_ends(self, limit: int) -> OutputSlice:
        """All of a short output; the beginning and the end of a longer one.

        What matters most is often at the end, such as the summary of a test run.
        """
        whole = self.read(0, limit)
        if whole.next_offset is None:
            return whole
        with self._lock:
            raw = self.path.read_bytes()[:self._size]
            truncated = self.storage_truncated
        head = _utf8_boundary(raw, 0, limit // 2)
        # Whole lines read better, unless a line is so long that it is most of the output.
        head = raw.rfind(b"\n", head - head // 4, head) + 1 or head
        if (code := _UNFINISHED_CODE.search(raw, 0, head)) is not None:
            head = code.start()
        tail = len(raw) - (limit - limit // 2)
        while tail < len(raw) and raw[tail] & 0xC0 == 0x80:
            tail += 1
        tail = raw.find(b"\n", tail, tail + limit // 8) + 1 or tail
        tail = _after_code(raw, tail)
        note = f"\n[{tail - head} bytes left out here; shell_output with offset={head} reads them]\n"
        return OutputSlice(
            text=_plain(raw[:head]) + note + _plain(raw[tail:]),
            offset=0,
            next_offset=head,
            stored_bytes=len(raw),
            storage_truncated=truncated,
            ends=True,
        )

    def discard(self) -> None:
        with self._lock:
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass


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
