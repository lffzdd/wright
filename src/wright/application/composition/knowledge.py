"""Wire the project knowledge base: its SQLite index, the search tool, and its status."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ...core.logger import get_logger
from ...core.paths import knowledge_index_path
from ...domain.model.llm.catalog import ModelRoute, ModelRouteError, ModelRouter
from ...domain.model.settings import KnowledgeSettings
from ...domain.model.tool_definition import Tool
from ...infrastructure.knowledge import ApiEmbedder, SqliteKnowledgeStore
from ...infrastructure.tools.knowledge import build_knowledge_tools
from ..knowledge import KnowledgeBase, resolve_sources

logger = get_logger(__name__)


def openai_style_route(router: ModelRouter | None, ref: str, purpose: str) -> tuple[ModelRoute | None, str]:
    """The route for an embedding or rerank model, or why it cannot be used.

    These endpoints are OpenAI-style (``/embeddings``, ``/rerank``) and take an
    API key, so a Messages-protocol provider or a sign-in token will not do.
    """
    if not ref.strip():
        return None, ""
    if router is None:
        return None, f"no model providers are loaded for the {purpose} model {ref.strip()}."
    try:
        route = router.route(ref)
    except ModelRouteError as exc:
        return None, f"{exc}."
    if route.protocol == "messages" or route.auth not in ("api_key", "none"):
        return None, f"{route.ref} needs an OpenAI-style endpoint with an API key for {purpose}."
    return route, ""


def open_knowledge_base(
    knowledge: KnowledgeSettings, project_root: Path, *, router: ModelRouter | None = None,
) -> KnowledgeBase:
    """Search over ``knowledge.paths``; the index lives in the project's state folder.

    With ``knowledge.embedding_model`` set and reachable, search is hybrid;
    otherwise it is keyword-only and ``embedding_problem`` says why.
    """
    store = SqliteKnowledgeStore(knowledge_index_path(project_root))
    route, problem = openai_style_route(router, knowledge.embedding_model, "embeddings")
    if problem:
        logger.warning("knowledge search stays keyword-only: %s", problem)
    embedder = ApiEmbedder(base_url=route.base_url, api_key=route.api_key, model=route.model) if route else None
    return KnowledgeBase(
        store, project_root, knowledge.paths,
        embedder=embedder, embedding_model=route.ref if route else "", embedding_problem=problem,
    )


def optional_knowledge_tools(
    knowledge: KnowledgeSettings, project_root: Path, *, enabled: bool | None = None,
    router: ModelRouter | None = None,
) -> list[Tool]:
    """No tool unless the knowledge base is on; ``enabled`` (--with-rag) overrides the setting.

    A search that calls an embedding API declares network access, so it asks first.
    """
    active = enabled if enabled is not None else knowledge.enabled
    if not active:
        return []
    base = open_knowledge_base(knowledge, project_root, router=router)
    return build_knowledge_tools(base, uses_network=base.embedder is not None)


def knowledge_status(
    knowledge: KnowledgeSettings, project_root: Path, *, router: ModelRouter | None = None,
) -> dict[str, Any]:
    """What the settings page shows: the sources, and what the index holds so far.

    Reads only; the index is built by the first search, not here.
    """
    sources = resolve_sources(project_root, knowledge.paths)
    index = knowledge_index_path(project_root)
    documents = chunks = 0
    embedded_with = ""
    if SqliteKnowledgeStore.exists(index):
        store = SqliteKnowledgeStore(index)
        counts = store.chunk_counts()
        documents, chunks = len(counts), sum(counts.values())
        embedded_with = store.get_meta("embedding_model")
    route, problem = openai_style_route(router, knowledge.embedding_model, "embeddings")
    return {
        "enabled": knowledge.enabled,
        "ready": any(source.ok for source in sources),
        "search": "hybrid" if route else "keyword",
        "embedding": {
            "model": knowledge.embedding_model, "problem": problem,
            "indexed": bool(route) and embedded_with == route.ref,
        },
        "index": {"path": str(index), "exists": index.is_file(), "documents": documents, "chunks": chunks},
        "sources": [
            {"entry": source.entry, "path": source.path, "ok": source.ok, "reason": source.reason}
            for source in sources
        ],
    }


__all__ = ["knowledge_status", "open_knowledge_base", "openai_style_route", "optional_knowledge_tools"]
