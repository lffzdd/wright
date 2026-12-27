"""Word (.docx) text for the knowledge base: headings, lists and tables, as Markdown."""

from __future__ import annotations

import re
import zipfile
from collections.abc import Iterator
from io import BytesIO
from xml.etree import ElementTree

MAX_XML_BYTES = 100_000_000
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
_HEADING = re.compile(r"heading (\d)", re.IGNORECASE)
_BREAKS = {f"{_W}tab": "\t", f"{_W}br": "\n", f"{_W}cr": "\n"}


class WordTextExtractor:
    suffixes = frozenset({".docx", ".docm"})
    text_suffix = ".md"
    paged = False

    def extract(self, data: bytes) -> str:
        try:
            with zipfile.ZipFile(BytesIO(data)) as archive:
                body = _part(archive, "word/document.xml").find(f"{_W}body")
                headings = _heading_styles(archive)
        except (zipfile.BadZipFile, KeyError, ElementTree.ParseError, RuntimeError, OSError) as exc:
            raise ValueError(f"unreadable Word document: {exc}") from exc
        return "\n\n".join(_blocks(body, headings)) if body is not None else ""


def _part(archive: zipfile.ZipFile, name: str) -> ElementTree.Element:
    if archive.getinfo(name).file_size > MAX_XML_BYTES:
        raise ValueError(f"{name} is too large")
    return ElementTree.fromstring(archive.read(name))


def _heading_styles(archive: zipfile.ZipFile) -> dict[str, int]:
    """Style ids of headings; the id depends on the language of Word, the name does not."""
    if "word/styles.xml" not in archive.namelist():
        return {}
    levels = {}
    for style in _part(archive, "word/styles.xml").iter(f"{_W}style"):
        match = _HEADING.fullmatch(_value(style.find(f"{_W}name")))
        if match:
            levels[style.get(f"{_W}styleId", "")] = int(match[1])
    return levels


def _value(element: ElementTree.Element | None) -> str:
    return element.get(f"{_W}val", "") if element is not None else ""


def _blocks(parent: ElementTree.Element, headings: dict[str, int]) -> Iterator[str]:
    for child in parent:
        if child.tag == f"{_W}p":
            text = _text(child).strip()
            if text:
                yield _prefix(child, headings) + text
        elif child.tag == f"{_W}tbl":
            rows = [
                " | ".join(" ".join(_text(cell).split()) for cell in row.iter(f"{_W}tc"))
                for row in child.iter(f"{_W}tr")
            ]
            yield "\n".join(rows)
        elif child.tag in (f"{_W}sdt", f"{_W}sdtContent"):  # a content control, such as a table of contents
            yield from _blocks(child, headings)


def _prefix(paragraph: ElementTree.Element, headings: dict[str, int]) -> str:
    level = headings.get(_value(paragraph.find(f"{_W}pPr/{_W}pStyle")))
    if level:
        return "#" * min(level, 6) + " "
    return "- " if paragraph.find(f"{_W}pPr/{_W}numPr") is not None else ""


def _text(element: ElementTree.Element) -> str:
    if element.tag == f"{_W}t":
        return element.text or ""
    if element.tag == _FALLBACK:  # the same text again, for old versions of Word
        return ""
    inside = "".join(_text(child) for child in element)
    return _BREAKS.get(element.tag, "") + inside + ("\n" if element.tag == f"{_W}p" else "")


__all__ = ["WordTextExtractor"]
