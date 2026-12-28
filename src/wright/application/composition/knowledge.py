"""Wire the knowledge base: its SQLite indexes, the search tool, and what the settings page does with it."""

from __future__ import annotations

import threading
from collections import defaultdict
from pathlib import Path
from typing import Any

from ...common.errors import coded
from ...core.logger import get_logger
from ...core.paths import knowledge_dir, knowledge_index_path
from ...domain.model.knowledge import KnowledgeError, KnowledgeSource
from ...domain.model.llm.catalog import ModelRoute, ModelRouteError, ModelRouter
from ...domain.model.settings import KnowledgeSettings
from ...domain.model.tool_definition import Tool
from ...infrastructure.knowledge import (
    AddedSources,
    ApiEmbedder,
    ApiReranker,
    HtmlTextExtractor,
    PdfTextExtractor,
    SqliteKnowledgeStore,
    WordTextExtractor,
    fetch_page,
    page_address,
    watch_paths,
)
from ...infrastructure.tools.knowledge import build_knowledge_tools
from ..knowledge import (
    IndexJobs,
    JobView,
    KnowledgeBase,
    checked_sources,
    resolve_sources,
    skipped_files,
    was_truncated,
)

logger = get_logger(__name__)

_JOBS = IndexJobs()
# Sessions and the settings page write the same index one at a time.
_INDEX_LOCKS: defaultdict[Path, threading.Lock] = defaultdict(threading.Lock)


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


def _index_path(project_root: Path | None) -> Path:
    return knowledge_dir(None) / "index.sqlite3" if project_root is None else knowledge_index_path(project_root)


def _sources(knowledge: KnowledgeSettings, project_root: Path | None) -> list[KnowledgeSource]:
    """What is searched for one project, or for all of them: ``knowledge.paths``, then what the person added."""
    added = AddedSources(knowledge_dir(project_root))
    if project_root is None:
        return added.all()
    excluded = set(added.excluded())
    named = resolve_sources(project_root, [entry for entry in knowledge.paths if entry.strip() not in excluded])
    # The defaults are a guess at what a project has.
    guessed = knowledge.paths == KnowledgeSettings().paths
    return [source for source in named if source.ok or not guessed] + added.all()


def open_knowledge_base(
    knowledge: KnowledgeSettings, project_root: Path, *, router: ModelRouter | None = None, watch: bool = False,
) -> KnowledgeBase:
    """Search over the project's documents and those of all projects.

    With ``knowledge.embedding_model`` set and reachable, search is hybrid;
    otherwise it is keyword-only and ``embedding_problem`` says why.
    """
    shared = _open_index(knowledge, None, router=router, watch=watch)
    return _open_index(knowledge, project_root, router=router, watch=watch, shared=shared)


def _open_index(
    knowledge: KnowledgeSettings, project_root: Path | None, *, router: ModelRouter | None, watch: bool = False,
    shared: KnowledgeBase | None = None,
) -> KnowledgeBase:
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
    index = _index_path(project_root)
    return KnowledgeBase(
        SqliteKnowledgeStore(index), project_root or knowledge_dir(None),
        sources=lambda: _sources(knowledge, project_root), shared=shared, lock=_INDEX_LOCKS[index],
        embedder=embedder, embedding_model=route.ref if route else "", embedding_problem=problem,
        extractors=(PdfTextExtractor(), WordTextExtractor(), HtmlTextExtractor()),
        reranker=reranker, rerank_problem=rerank_problem, watch=watch_paths if watch else None,
    )


def optional_knowledge_tools(
    knowledge: KnowledgeSettings, project_root: Path, *, enabled: bool | None = None,
    router: ModelRouter | None = None,
) -> list[Tool]:
    """No tool unless the knowledge base is on; ``enabled`` (--with-rag) overrides the setting."""
    active = enabled if enabled is not None else knowledge.enabled
    if not active:
        return []
    # A session's base lives as long as the session, so it watches the files instead of scanning.
    return build_knowledge_tools(open_knowledge_base(knowledge, project_root, router=router, watch=True))


class KnowledgeLibrary:
    """The knowledge base as the settings page and the command line manage it.

    ``everywhere`` picks the documents of all projects instead of this one's.
    """

    def __init__(self, knowledge: KnowledgeSettings, project_root: Path | None, router: ModelRouter | None = None) -> None:
        self._settings = knowledge
        self._project = project_root
        self._router = router

    def status(self) -> dict[str, Any]:
        """The sources, and what the indexes hold so far. Reads only."""
        knowledge = self._settings
        route, problem = openai_style_route(self._router, knowledge.embedding_model, "embeddings")
        rerank_route, rerank_problem = openai_style_route(self._router, knowledge.rerank_model, "reranking")
        model = route.ref if route else ""
        return {
            "enabled": knowledge.enabled,
            "search": "hybrid" if route else "keyword",
            "embedding": {"model": knowledge.embedding_model, "problem": problem},
            "rerank": {"model": knowledge.rerank_model, "problem": rerank_problem, "active": rerank_route is not None},
            "project": self._scope_view(self._project, model) if self._project is not None else None,
            "everywhere": self._scope_view(None, model),
        }

    def start(self, *, rebuild: bool = False) -> None:
        """Bring both indexes up to date in the background."""
        for root in dict.fromkeys((self._project, None)):
            base = _open_index(self._settings, root, router=self._router)
            _JOBS.start(str(_index_path(root)), base.rebuild if rebuild else base.refresh)

    def refresh(self) -> None:
        """Bring both indexes up to date now."""
        for root in dict.fromkeys((self._project, None)):
            _open_index(self._settings, root, router=self._router).refresh()

    def add_path(self, text: str, everywhere: bool) -> None:
        root = self._root(everywhere)
        path = Path(text.strip()).expanduser()
        if not path.is_absolute():
            path = (self._project or Path.cwd()) / path
        path = path.resolve()
        if not text.strip() or not path.exists():
            raise coded(KnowledgeError(f"{text} does not exist"), "error.knowledge_missing", name=text)
        added = AddedSources(knowledge_dir(root))
        named = resolve_sources(root, self._settings.paths) if root is not None else []
        entry = next((source.entry for source in named if source.path == str(path)), None)
        if entry is None:
            added.add_path(path)
        else:
            added.include(entry)

    def add_file(self, name: str, content: bytes, everywhere: bool) -> None:
        AddedSources(knowledge_dir(self._root(everywhere))).add_file(name, content)

    def add_page(self, url: str, everywhere: bool) -> None:
        """Fetch a page and keep a copy; again for one that is there already."""
        AddedSources(knowledge_dir(self._root(everywhere))).add_page(fetch_page(url))

    def remove(self, source_id: str, everywhere: bool) -> None:
        root = self._root(everywhere)
        source = self._source(source_id, root)
        added = AddedSources(knowledge_dir(root))
        if source.id.startswith("setting:"):
            added.exclude(source.entry)
        else:
            added.remove(source)

    def find(self, name: str, everywhere: bool) -> str:
        """The id of the source that a person names in a terminal."""
        path = str(Path(name).expanduser().resolve())
        for source in _sources(self._settings, self._root(everywhere)):
            if name in (source.id, source.entry, source.key) or source.path == path:
                return source.id
        try:
            return f"page:{page_address(name)}"
        except KnowledgeError:
            return name

    def files(self, source_id: str, everywhere: bool) -> dict[str, Any]:
        """What the index holds of one source, and the files it left out with why. Reads only."""
        root = self._root(everywhere)
        source = self._source(source_id, root)
        index = _index_path(root)
        if not SqliteKnowledgeStore.exists(index):
            return {"documents": [], "skipped": []}
        store = SqliteKnowledgeStore(index)

        def inside(key: str) -> str:
            return key[len(source.key):].lstrip("/") or source.key

        return {
            "documents": [
                {"path": inside(key), "size": document.size}
                for key, document in sorted(store.documents().items()) if _belongs(source, key)
            ],
            "skipped": [
                {"path": inside(key), "reason": reason}
                for key, reason in sorted(skipped_files(store)) if _belongs(source, key)
            ],
        }

    def search(self, query: str, top_k: int = 5) -> dict[str, Any]:
        """The hits as the tool would rank them, with how each was found."""
        if self._project is None:
            base = _open_index(self._settings, None, router=self._router)
        else:
            base = open_knowledge_base(self._settings, self._project, router=self._router)
        hits = base.search(query, top_k=max(1, min(top_k, 10)))
        return {
            "mode": base.last_mode, "reranked": base.last_reranked, "note": base.search_note(),
            "hits": [{**hit.to_dict(), "methods": list(hit.methods)} for hit in hits],
        }

    def _source(self, source_id: str, root: Path | None) -> KnowledgeSource:
        source = next((source for source in _sources(self._settings, root) if source.id == source_id), None)
        if source is None:
            raise coded(KnowledgeError(f"{source_id} is not in the list"), "error.knowledge_unknown", name=source_id)
        return source

    def _root(self, everywhere: bool) -> Path | None:
        if everywhere:
            return None
        if self._project is None:
            raise KnowledgeError("open a project first")
        return self._project

    def _scope_view(self, root: Path | None, model: str) -> dict[str, Any]:
        index = _index_path(root)
        job = _JOBS.view(str(index))
        documents: dict[str, tuple[int, bool]] = {}
        skipped: list[tuple[str, str]] = []
        checked: set[str] = set()
        truncated = False
        if SqliteKnowledgeStore.exists(index):
            store = SqliteKnowledgeStore(index)
            documents = {
                key: (document.chunks, not model or document.model == model) for key, document in store.documents().items()
            }
            skipped, checked, truncated = skipped_files(store), checked_sources(store), was_truncated(store)
        return {
            "sources": [_source_view(source, documents, skipped, checked, job) for source in _sources(self._settings, root)],
            "truncated": truncated,
            "job": {"running": job.running, "done": job.done, "total": job.total, "error": job.error},
        }


def _belongs(source: KnowledgeSource, key: str) -> bool:
    return not source.key or key == source.key or key.startswith(f"{source.key}/")


def _source_view(
    source: KnowledgeSource, documents: dict[str, tuple[int, bool]], skipped: list[tuple[str, str]], checked: set[str],
    job: JobView,
) -> dict[str, Any]:
    mine = [found for key, found in documents.items() if _belongs(source, key)]
    left_out = [reason for key, reason in skipped if _belongs(source, key)]
    path = Path(source.path)
    folder = source.ok and path.is_dir()
    reason = source.reason
    if source.ok and source.id in checked and not mine:
        reason = left_out[0] if len(left_out) == 1 and not folder else "nothing"
    if reason:
        state = "problem"
    elif source.id in checked and all(ready for _chunks, ready in mine):
        state = "ready"
    else:
        state = "working" if job.running else "waiting"
    return {
        "id": source.id, "kind": source.kind, "name": source.entry, "path": source.path, "folder": folder,
        **({"url": source.key} if source.kind == "page" else {}), "fetched": source.fetched or None,
        "size": path.stat().st_size if source.ok and not folder else None,
        "state": state, "reason": reason, "documents": len(mine), "passages": sum(chunks for chunks, _ready in mine),
        "skipped_count": len(left_out) if folder else 0,
    }


__all__ = ["KnowledgeLibrary", "open_knowledge_base", "openai_style_route", "optional_knowledge_tools"]
