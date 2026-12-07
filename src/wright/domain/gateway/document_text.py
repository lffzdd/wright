"""Domain gateway port for turning non-text documents (PDF…) into searchable text."""

from __future__ import annotations

from typing import Protocol


class DocumentTextExtractor(Protocol):
    """Reads the text out of document formats the knowledge base cannot read as UTF-8."""

    #: Lower-case file suffixes this extractor reads, such as ``.pdf``.
    suffixes: frozenset[str]

    def extract(self, data: bytes) -> str:
        """The document's text; raises ValueError when it cannot be read."""
        ...


__all__ = ["DocumentTextExtractor"]
