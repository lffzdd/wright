"""Domain gateway port for the knowledge index."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Protocol, runtime_checkable

from ..model.knowledge import KnowledgeChunk, StoredDocument


@runtime_checkable
class KnowledgeStore(Protocol):
    """Documents, their chunks, and keyword and vector lookup over the chunks."""

    def documents(self) -> dict[str, StoredDocument]:
        """Every indexed document by its path."""
        ...

    def put_document(self, document: StoredDocument, chunks: Sequence[KnowledgeChunk]) -> None:
        """Replace one document and all its chunks."""
        ...

    def touch_document(self, document: StoredDocument) -> None:
        """Record a new stat for a document whose content did not change."""
        ...

    def remove_documents(self, paths: Iterable[str]) -> None:
        """Drop documents and their chunks."""
        ...

    def keyword_search(self, query: str, limit: int, within: Sequence[str] | None = None) -> list[tuple[KnowledgeChunk, float]]:
        """Chunks matching the query's words, best first; higher scores are better.

        ``within``: only documents stored as one of these keys or under it; an empty key is all of them.
        """
        ...

    def vector_search(
        self, vector: Sequence[float], limit: int, within: Sequence[str] | None = None,
    ) -> list[tuple[KnowledgeChunk, float]]:
        """Chunks closest to the vector by cosine similarity, best first; ``within`` as above."""
        ...

    def chunk_counts(self) -> dict[str, int]:
        """Chunks per document path."""
        ...

    def models(self) -> set[str]:
        """The embedding models the documents' vectors came from; empty text for documents without vectors."""
        ...

    def get_meta(self, key: str) -> str:
        """A stored value, or an empty string."""
        ...

    def set_meta(self, key: str, value: str) -> None:
        ...


__all__ = ["KnowledgeStore"]
