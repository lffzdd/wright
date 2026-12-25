"""Lines of a file as grep, compilers and editors count them."""

from __future__ import annotations

import re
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


def with_line_ends_of(existing: str, text: str) -> str:
    """``text`` with the line ends of the file it goes into, when all of that file's are Windows ones.

    Models write ``\\n`` whatever a file has; taken as it is, their text would not be found
    there, or leave the file with both kinds.
    """
    windows = existing.count("\r\n")
    if not windows or windows != existing.count("\n"):
        return text
    return re.sub(r"\r?\n", "\r\n", text)


__all__ = ["bare_lines", "file_lines", "with_line_ends_of"]
