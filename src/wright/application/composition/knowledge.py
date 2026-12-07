"""Wire the project knowledge base: its SQLite index, the search tool, and its status."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ...core.logger import get_logger
from ...core.paths import knowledge_index_path
from ...domain.model.llm.catalog import ModelRoute, ModelRouteError, ModelRouter
from ...domain.model.settings import KnowledgeSettings
from ...domain.model.tool_definition import Tool
from ...infrastructure.knowledge import (
    ApiEmbedder,
    ApiReranker,
    PdfTextExtractor,
    SqliteKnowledgeStore,
    watch_paths,
)
from ...infrastructure.tools.knowledge import build_knowledge_tools
from ..knowledge import KnowledgeBase, resolve_sources, skipped_files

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
    knowledge: KnowledgeSettings, project_root: Path, *, router: ModelRouter | None = None, watch: bool = False,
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
    rerank_route, rerank_problem = openai_style_route(router, knowledge.rerank_model, "reranking")
    if rerank_problem:
        logger.warning("knowledge search is not reranked: %s", rerank_problem)
    reranker = None
    if rerank_route is not None:
        reranker = ApiReranker(base_url=rerank_route.base_url, api_key=rerank_route.api_key, model=rerank_route.model)
    return KnowledgeBase(
        store, project_root, knowledge.paths,
        embedder=embedder, embedding_model=route.ref if route else "", embedding_problem=problem,
        extractors=(PdfTextExtractor(),), reranker=reranker, rerank_problem=rerank_problem,
        watch=watch_paths if watch else None,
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
    # A session's base lives as long as the session, so it watches the files instead of scanning.
    base = open_knowledge_base(knowledge, project_root, router=router, watch=True)
    return build_knowledge_tools(base, uses_network=base.embedder is not None or base.reranker is not None)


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
    files: list[dict[str, Any]] = []
    if SqliteKnowledgeStore.exists(index):
        store = SqliteKnowledgeStore(index)
        counts = store.chunk_counts()
        documents, chunks = len(counts), sum(counts.values())
        embedded_with = store.get_meta("embedding_model")
        files = [{"path": path, "status": "indexed", "chunks": count} for path, count in sorted(counts.items())]
        files += [{"path": path, "status": "skipped", "reason": reason} for path, reason in skipped_files(store)]
    route, problem = openai_style_route(router, knowledge.embedding_model, "embeddings")
    rerank_route, rerank_problem = openai_style_route(router, knowledge.rerank_model, "reranking")
    return {
        "enabled": knowledge.enabled,
        "ready": any(source.ok for source in sources),
        "search": "hybrid" if route else "keyword",
        "embedding": {
            "model": knowledge.embedding_model, "problem": problem,
            "indexed": bool(route) and embedded_with == route.ref,
        },
        "rerank": {"model": knowledge.rerank_model, "problem": rerank_problem, "active": rerank_route is not None},
        "index": {"path": str(index), "exists": index.is_file(), "documents": documents, "chunks": chunks},
        "files": files,
        "sources": [
            {"entry": source.entry, "path": source.path, "ok": source.ok, "reason": source.reason}
            for source in sources
        ],
    }


def rebuild_knowledge(
    knowledge: KnowledgeSettings, project_root: Path, *, router: ModelRouter | None = None,
) -> dict[str, Any]:
    """Build the index again from the files; what changed, then the status the page shows."""
    base = open_knowledge_base(knowledge, project_root, router=router)
    report = base.rebuild()
    return {"report": report.as_dict(), "status": knowledge_status(knowledge, project_root, router=router)}


def try_knowledge_search(
    knowledge: KnowledgeSettings, project_root: Path, query: str, top_k: int = 5,
    *, router: ModelRouter | None = None,
) -> dict[str, Any]:
    """A search from the settings page: the hits as the tool would rank them, with full scores."""
    base = open_knowledge_base(knowledge, project_root, router=router)
    hits = base.search(query, top_k=max(1, min(top_k, 10)))
    return {
        "mode": base.last_mode,
        "reranked": base.last_reranked,
        "note": base.search_note(),
        "hits": [hit.to_dict() for hit in hits],
    }


__all__ = [
    "knowledge_status", "open_knowledge_base", "openai_style_route", "optional_knowledge_tools",
    "rebuild_knowledge", "try_knowledge_search",
]
