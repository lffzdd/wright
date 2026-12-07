"""Domain gateway port for rerank models."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol


class IReranker(Protocol):
    """Scores how well each document answers a query."""

    def rerank(self, query: str, documents: Sequence[str]) -> list[tuple[int, float]]:
        """(index into ``documents``, relevance) pairs, best first; raises on failure."""
        ...


__all__ = ["IReranker"]
