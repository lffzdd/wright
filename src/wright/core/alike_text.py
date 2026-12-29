"""Text that is the same but for how it is typed: curly quotes, long dashes, odd spaces, spaces at the end of a line.

Models write the plain characters whatever a file has. The characters and the
order of the attempts are those of Codex's ``seek_sequence`` and OpenCode's
``edit``: first typed marks, then white space at line ends.
"""

from __future__ import annotations

from difflib import SequenceMatcher

from .text_lines import file_lines

_PLAIN = {
    **dict.fromkeys(map(ord, "‘’‚‛"), "'"),
    **dict.fromkeys(map(ord, "“”„‟"), '"'),
    **dict.fromkeys(map(ord, "‐‑‒–—―−"), "-"),
    **dict.fromkeys(map(ord, "\u00a0\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u202f\u205f\u3000"), " "),
}
# Comparing takes the square of the length; a longer replacement is taken as it was written.
_COMPARED_CHARS = 5_000

Span = tuple[int, int]


def plain(text: str) -> str:
    """``text`` with plain quotes, dashes and spaces. Every character stays one, so places stay the same."""
    return text.translate(_PLAIN)


def typed_alike(content: str, wanted: str) -> list[Span]:
    """Where ``content`` has ``wanted`` with other quotes, dashes or spaces."""
    there, asked = plain(content), plain(wanted)
    found: list[Span] = []
    start = there.find(asked) if asked else -1
    while start >= 0:
        found.append((start, start + len(asked)))
        start = there.find(asked, start + len(asked))
    return found


def ends_alike(content: str, wanted: str) -> list[Span]:
    """Where whole lines of ``content`` are those of ``wanted`` but for white space at their ends."""
    asked = [plain(line).rstrip() for line in file_lines(wanted)]
    if not any(asked):
        return []
    lines = file_lines(content)
    there = [plain(line).rstrip() for line in lines]
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line))
    found: list[Span] = []
    index = 0
    while index + len(asked) <= len(there):
        if there[index:index + len(asked)] != asked:
            index += 1
            continue
        last = index + len(asked) - 1
        end = starts[last + 1]
        if not wanted.endswith("\n"):
            end = starts[last] + len(lines[last].rstrip("\r\n"))
        found.append((starts[index], end))
        index += len(asked)
    return found


def keep_marks(there: str, wanted: str) -> str:
    """``wanted`` with the quotes, dashes and spaces of ``there`` wherever the two say the same."""
    if len(there) + len(wanted) > _COMPARED_CHARS:
        return wanted
    parts = SequenceMatcher(None, plain(there), plain(wanted), autojunk=False).get_opcodes()
    return "".join(there[a:b] if kind == "equal" else wanted[c:d] for kind, a, b, c, d in parts)


__all__ = ["Span", "ends_alike", "keep_marks", "plain", "typed_alike"]
