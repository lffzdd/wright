"""Domain gateway port for knowledge retrieval providers."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from ..model.knowledge import KnowledgeHit


@runtime_checkable
class KnowledgeProvider(Protocol):
    """Port for knowledge base retrieval."""

    def search(self, query: str, top_k: int) -> list[KnowledgeHit]:
        """返回项目内的命中列表；不可用时抛 KnowledgeUnavailable。"""
        ...


@runtime_checkable
class SearchesSources(Protocol):
    """A provider that can be kept to some of its sources, by their ``KnowledgeSource`` references."""

    def only(self, sources: Sequence[str]) -> KnowledgeProvider:
        """The same documents, searched in these sources alone."""
        ...


@runtime_checkable
class ExplainsSearch(Protocol):
    """A provider that can say why its last search was narrower than configured."""

    def search_note(self) -> str:
        """Empty when the last search ran as configured."""
        ...


__all__ = ["ExplainsSearch", "KnowledgeProvider", "SearchesSources"]
