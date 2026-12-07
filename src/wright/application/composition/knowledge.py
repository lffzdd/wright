"""Wire the project knowledge base: its SQLite index, the search tool, and its status."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ...core.paths import knowledge_index_path
from ...domain.model.settings import KnowledgeSettings
from ...domain.model.tool_definition import Tool
from ...infrastructure.knowledge import SqliteKnowledgeStore
from ...infrastructure.tools.knowledge import build_knowledge_tools
from ..knowledge import KnowledgeBase, resolve_sources


def open_knowledge_base(knowledge: KnowledgeSettings, project_root: Path) -> KnowledgeBase:
    """Keyword search over ``knowledge.paths``; the index lives in the project's state folder."""
    store = SqliteKnowledgeStore(knowledge_index_path(project_root))
    return KnowledgeBase(store, project_root, knowledge.paths)


def optional_knowledge_tools(
    knowledge: KnowledgeSettings, project_root: Path, *, enabled: bool | None = None,
) -> list[Tool]:
    """No tool unless the knowledge base is on; ``enabled`` (--with-rag) overrides the setting."""
    active = enabled if enabled is not None else knowledge.enabled
    if not active:
        return []
    return build_knowledge_tools(open_knowledge_base(knowledge, project_root))


def knowledge_status(knowledge: KnowledgeSettings, project_root: Path) -> dict[str, Any]:
    """What the settings page shows: the sources, and what the index holds so far.

    Reads only; the index is built by the first search, not here.
    """
    sources = resolve_sources(project_root, knowledge.paths)
    index = knowledge_index_path(project_root)
    documents = chunks = 0
    if SqliteKnowledgeStore.exists(index):
        counts = SqliteKnowledgeStore(index).chunk_counts()
        documents, chunks = len(counts), sum(counts.values())
    return {
        "enabled": knowledge.enabled,
        "ready": any(source.ok for source in sources),
        "search": "keyword",
        "index": {"path": str(index), "exists": index.is_file(), "documents": documents, "chunks": chunks},
        "sources": [
            {"entry": source.entry, "path": source.path, "ok": source.ok, "reason": source.reason}
            for source in sources
        ],
    }


__all__ = ["knowledge_status", "open_knowledge_base", "optional_knowledge_tools"]
