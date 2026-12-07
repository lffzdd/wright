"""Passages follow the document's structure and always know their start line."""

from __future__ import annotations

from io import BytesIO

from pypdf import PdfWriter

from wright.application.knowledge.chunking import chunk_document
from wright.infrastructure.knowledge import PdfTextExtractor


def _line_of(text: str, passage) -> str:
    return text.splitlines()[passage.line - 1]


def test_markdown_splits_at_headings_and_keeps_fenced_hashes_inside():
    text = "# Title\nintro\n\n## Install\n" + "pip install x\n" * 40 + "```\n# not a heading\n```\n\n## Use\nrun it\n"
    passages = chunk_document(".md", text, size=300, overlap=0)
    starts = [_line_of(text, passage) for passage in passages]
    assert starts[0] == "# Title"
    assert "## Install" in starts and "## Use" in starts
    assert not any(start == "# not a heading" for start in starts)


def test_python_splits_at_top_level_definitions_with_decorators_and_comments():
    body = "    return 1\n" * 30
    text = (
        "import os\n\n\n# helper for a\n@decorator\ndef a():\n" + body
        + "\n\nclass B:\n    def m(self):\n" + "        pass\n" * 30
    )
    passages = chunk_document(".py", text, size=420, overlap=0)
    firsts = [_line_of(text, passage) for passage in passages]
    assert "# helper for a" in firsts
    assert "class B:" in firsts
    # Every passage is the text found at its line.
    for passage in passages:
        assert text.splitlines(keepends=True)[passage.line - 1] == passage.text.splitlines(keepends=True)[0]


def test_a_block_too_large_is_cut_into_overlapping_line_windows():
    text = "".join(f"line {index:03d} of a long paragraph\n" for index in range(100))
    passages = chunk_document(".txt", text, size=300, overlap=60)
    assert len(passages) > 1
    assert all(len(passage.text) <= 300 for passage in passages)
    assert _line_of(text, passages[0]) == "line 000 of a long paragraph"
    # Consecutive windows share a line or two.
    first_end = passages[0].text.splitlines()[-1]
    assert first_end in passages[1].text


def test_a_single_huge_line_is_cut_by_characters_on_its_own_line():
    passages = chunk_document(".txt", "short\n\n" + "x" * 1000 + "\n", size=300, overlap=50)
    assert passages[0].text.startswith("short")
    assert {passage.line for passage in passages[1:]} == {3}
    assert all(len(passage.text) <= 300 for passage in passages)


def test_broken_python_falls_back_to_blocks():
    passages = chunk_document(".py", "def broken(:\n    pass\n\ndef ok():\n    pass\n", size=40, overlap=0)
    assert [passage.line for passage in passages] == [1, 4]


def test_pdf_text_is_read_page_by_page():
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    data = BytesIO()
    writer.write(data)
    assert PdfTextExtractor().extract(data.getvalue()) == ""
    try:
        PdfTextExtractor().extract(b"not a pdf")
    except ValueError as exc:
        assert "unreadable PDF" in str(exc)
    else:
        raise AssertionError("a broken PDF must raise ValueError")
