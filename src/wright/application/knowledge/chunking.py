"""Split a document into passages along its own structure.

Every passage is a run of whole lines, so its start line is exact. The file
type picks the boundaries: Markdown headings, Python top-level definitions
(through ``ast``), top-level blocks in other code, paragraphs elsewhere.
Neighbouring small blocks are packed together up to ``size`` characters; a
block larger than that is cut into line windows that overlap by about
``overlap`` characters, and a single line longer than ``size`` is cut by
characters.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Sequence
from dataclasses import dataclass

MARKDOWN = frozenset({".md", ".markdown", ".mdx", ".rst"})
PYTHON = frozenset({".py", ".pyi"})
CODE = frozenset({
    ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".go", ".rs", ".java", ".kt", ".kts", ".scala", ".swift",
    ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".rb", ".php", ".lua", ".sh", ".bash", ".zsh", ".sql",
})
_HEADING = re.compile(r"^(#{1,6}\s|=+\s*$|-+\s*$)")


@dataclass(frozen=True)
class Passage:
    text: str
    # 1-based line the passage starts on.
    line: int


def chunk_document(suffix: str, text: str, size: int = 1_200, overlap: int = 150) -> list[Passage]:
    """Passages of ``text``, a file with this ``suffix`` (``.md``, ``.py``…)."""
    lines = text.splitlines(keepends=True)
    if not lines:
        return []
    suffix = suffix.lower()
    if suffix in MARKDOWN:
        starts = _markdown_starts(lines)
    elif suffix in PYTHON:
        starts = _python_starts(text, lines) or _block_starts(lines)
    elif suffix in CODE:
        starts = _block_starts(lines)
    else:
        starts = _paragraph_starts(lines)
    blocks = _blocks(starts, len(lines))
    passages = [passage for start, end in _pack(lines, blocks, size) for passage in _cut(lines, start, end, size, overlap)]
    return [passage for passage in passages if passage.text.strip()]


def _markdown_starts(lines: Sequence[str]) -> list[int]:
    """A section starts at each ATX heading, or at the title line above a setext underline."""
    starts = [0]
    fenced = False
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            fenced = not fenced
        if fenced:
            continue
        if line.startswith("#") and _HEADING.match(line):
            starts.append(index)
        elif index > 0 and stripped and set(stripped) <= {"=", "-"} and len(stripped) >= 3 and lines[index - 1].strip():
            starts.append(index - 1)
    return starts


def _python_starts(text: str, lines: Sequence[str]) -> list[int]:
    """Each top-level statement, with its decorators and the comment lines right above it."""
    try:
        module = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    starts = [0]
    for node in module.body:
        first = min([node.lineno, *(item.lineno for item in getattr(node, "decorator_list", []))]) - 1
        while first > 0 and lines[first - 1].lstrip().startswith("#"):
            first -= 1
        starts.append(first)
    return starts


def _block_starts(lines: Sequence[str]) -> list[int]:
    """Top-level blocks: an unindented line right after a blank one starts a new block."""
    starts = [0]
    for index in range(1, len(lines)):
        line = lines[index]
        if line.strip() and not line[0].isspace() and not lines[index - 1].strip():
            starts.append(index)
    return starts


def _paragraph_starts(lines: Sequence[str]) -> list[int]:
    starts = [0]
    for index in range(1, len(lines)):
        if lines[index].strip() and not lines[index - 1].strip():
            starts.append(index)
    return starts


def _blocks(starts: Sequence[int], total: int) -> list[tuple[int, int]]:
    """Half-open line ranges [start, end) covering every line once."""
    ordered = sorted({start for start in starts if 0 <= start < total} | {0})
    return [(start, ordered[index + 1] if index + 1 < len(ordered) else total) for index, start in enumerate(ordered)]


def _size(lines: Sequence[str], start: int, end: int) -> int:
    return sum(len(line) for line in lines[start:end])


def _pack(lines: Sequence[str], blocks: Sequence[tuple[int, int]], size: int) -> list[tuple[int, int]]:
    """Join neighbouring blocks while they fit in ``size``; a block alone may be larger."""
    packed: list[tuple[int, int]] = []
    for start, end in blocks:
        if packed and _size(lines, packed[-1][0], end) <= size:
            packed[-1] = (packed[-1][0], end)
        else:
            packed.append((start, end))
    return packed


def _cut(lines: Sequence[str], start: int, end: int, size: int, overlap: int) -> list[Passage]:
    """One passage for a range that fits; overlapping line windows for one that does not."""
    if _size(lines, start, end) <= size:
        return [Passage("".join(lines[start:end]), start + 1)]
    passages: list[Passage] = []
    first = start
    while first < end:
        last, used = first, 0
        while last < end and (last == first or used + len(lines[last]) <= size):
            used += len(lines[last])
            last += 1
        if last == first + 1 and used > size:
            passages.extend(_cut_line(lines[first], first + 1, size, overlap))
        else:
            passages.append(Passage("".join(lines[first:last]), first + 1))
        if last >= end:
            break
        # Step back over whole lines worth about ``overlap`` characters, always moving forward.
        back, carried = last, 0
        while back - 1 > first and carried + len(lines[back - 1]) <= overlap:
            back -= 1
            carried += len(lines[back])
        first = back
    return passages


def _cut_line(line: str, number: int, size: int, overlap: int) -> list[Passage]:
    step = max(size - overlap, 1)
    return [Passage(line[offset:offset + size], number) for offset in range(0, len(line), step)]


__all__ = ["Passage", "chunk_document"]
