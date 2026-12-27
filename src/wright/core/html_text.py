"""Readable text of an HTML page: headings, links, lists and code without the page's chrome."""

from __future__ import annotations

import re
from html.parser import HTMLParser

_SKIP = {"script", "style", "noscript", "template", "svg", "head", "iframe", "nav", "footer", "aside", "form"}
_MAIN = {"article", "main"}
_BLOCK = {
    "p", "div", "section", "article", "main", "header",
    "table", "tr", "ul", "ol", "dl", "dt", "dd", "blockquote", "figure", "br", "hr",
}
_HEADINGS = {"h1": "#", "h2": "##", "h3": "###", "h4": "####", "h5": "#####", "h6": "######"}


class _TextExtractor(HTMLParser):
    """Keep headings, links, list items and code; drop chrome, scripts and styling."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.main_parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._main = 0
        self._in_title = False
        self._pre = 0
        self._href: list[str | None] = []

    def _emit(self, text: str) -> None:
        self.parts.append(text)
        if self._main:
            self.main_parts.append(text)

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag in _SKIP:
            self._skip += 1
            return
        if self._skip:
            return
        if tag in _MAIN:
            self._main += 1
        if tag in _HEADINGS:
            self._emit(f"\n\n{_HEADINGS[tag]} ")
        elif tag == "li":
            self._emit("\n- ")
        elif tag == "pre":
            self._pre += 1
            self._emit("\n```\n")
        elif tag == "code" and not self._pre:
            self._emit("`")
        elif tag in {"td", "th"}:
            self._emit(" | ")
        elif tag == "a":
            href = dict(attrs).get("href")
            self._href.append(href if href and not href.startswith(("javascript:", "#")) else None)
            if self._href[-1]:
                self._emit("[")
        elif tag in _BLOCK:
            self._emit("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in _SKIP:
            self._skip = max(0, self._skip - 1)
            return
        if self._skip:
            return
        if tag in _HEADINGS:
            self._emit("\n")
        elif tag == "pre":
            self._pre = max(0, self._pre - 1)
            self._emit("\n```\n")
        elif tag == "code" and not self._pre:
            self._emit("`")
        elif tag == "a" and self._href:
            href = self._href.pop()
            if href:
                self._emit(f"]({href})")
        elif tag in _BLOCK:
            self._emit("\n")
        if tag in _MAIN:
            self._main = max(0, self._main - 1)

    def handle_data(self, data):
        if self._in_title and not self.title:
            self.title = data.strip()
        if self._skip:
            return
        self._emit(data if self._pre else re.sub(r"\s+", " ", data))

    def text(self) -> str:
        main = "".join(self.main_parts).strip()
        raw = main or "".join(self.parts)
        text = re.sub(r"[ \t]+\n", "\n", raw)
        return re.sub(r"\n{3,}", "\n\n", text).strip()


def html_to_text(html: str) -> tuple[str, str]:
    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    return parser.title, parser.text()


__all__ = ["html_to_text"]
