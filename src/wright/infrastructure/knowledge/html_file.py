"""Text of saved web pages for the knowledge base."""

from __future__ import annotations

import re

from ...core.html_text import html_to_text

_CHARSET = re.compile(rb"charset=[\"']?([\w-]+)", re.IGNORECASE)


def decode_html(data: bytes) -> str:
    """UTF-8, or the encoding that the page names."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        named = _CHARSET.search(data[:4_096])
        try:
            return data.decode(named[1].decode("ascii") if named else "utf-8", errors="replace")
        except LookupError:
            return data.decode("utf-8", errors="replace")


class HtmlTextExtractor:
    suffixes = frozenset({".html", ".htm", ".xhtml"})
    text_suffix = ".md"
    paged = False

    def extract(self, data: bytes) -> str:
        return html_to_text(decode_html(data))[1]


__all__ = ["HtmlTextExtractor", "decode_html"]
