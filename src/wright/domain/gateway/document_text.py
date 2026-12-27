"""Domain gateway port for turning non-text documents (PDF…) into searchable text."""

from __future__ import annotations

from typing import Protocol


class DocumentTextExtractor(Protocol):
    """Reads the text out of document formats the knowledge base cannot read as UTF-8."""

    #: Lower-case file suffixes this extractor reads, such as ``.pdf``.
    suffixes: frozenset[str]
    #: The file type its text is split into passages as; ``.md`` when it keeps headings.
    text_suffix: str
    #: Whether ``[page N]`` lines in the text say where each page starts.
    paged: bool

    def extract(self, data: bytes) -> str:
        """The document's text; empty when there is none, and ValueError when it cannot be read."""
        ...


__all__ = ["DocumentTextExtractor"]
