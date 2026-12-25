"""Lines of a file as grep, compilers and editors count them."""

from __future__ import annotations

from io import StringIO


def file_lines(text: str) -> list[str]:
    """Lines with their ends. Only a newline ends one.

    ``str.splitlines`` also breaks at form feeds and other separators, which source
    files do contain, and every line number after them would then be wrong.
    """
    return list(StringIO(text, newline="\n"))


def bare_lines(text: str) -> list[str]:
    """The same lines without their ends."""
    return [line.rstrip("\r\n") for line in file_lines(text)]


__all__ = ["bare_lines", "file_lines"]
