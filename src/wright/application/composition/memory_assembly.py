"""Construct the memory store, service, manager, tools and egress guard.

MemoryManager does not create these. Callers that need a working manager use
this module.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ...core.logger import get_logger
from ...domain.model.llm.catalog import ModelRouter
from ...domain.policy.memory import EpisodePolicy, ExtractPolicy
from ...infrastructure.knowledge import ApiEmbedder
from ...infrastructure.llm.context_selector import LlmContextSelector
from ...infrastructure.persistence.memory import (
    SessionEvidenceSource,
    SqliteMemoryStore,
    memory_dir,
)
from ...infrastructure.publishing.unpushed import read_unpushed
from ..memory.egress import EgressGuard
from ..memory.manager import MemoryManager
from ..memory.service import MemoryService
from ..memory.tools import build_memory_tools
from ..memory.vectors import MemoryVectors
from .knowledge import openai_style_route

logger = get_logger(__name__)


# Recall waits for this call at the start of a turn; past it, words alone decide.
EMBED_TIMEOUT = 8.0


def _vectors(store: SqliteMemoryStore, embedding_model: str, router: ModelRouter | None) -> MemoryVectors | None:
    route, problem = openai_style_route(router, embedding_model, "embeddings")
    if problem:
        logger.warning("memory recall stays keyword-only: %s", problem)
    if route is None:
        return None
    embedder = ApiEmbedder(base_url=route.base_url, api_key=route.api_key, model=route.model, timeout=EMBED_TIMEOUT)
    return MemoryVectors(store, embedder, route.ref)


def assemble_memory_manager(
    llm,
    selector_llm=None,
    directory: Path | None = None,
    *,
    episode_policy: EpisodePolicy | None = None,
    extract_policy: ExtractPolicy | None = None,
    session_repository: Any = None,
    turn_recall: bool = True,
    auto_extract: bool = True,
    embedding_model: str = "",
    router: ModelRouter | None = None,
) -> MemoryManager:
    """Create the store and service, then hand them to a MemoryManager."""
    root = (directory or memory_dir()).expanduser().resolve()
    policy = episode_policy or EpisodePolicy()
    holder: dict[str, MemoryManager] = {}

    def query(messages, **kwargs):
        return holder["manager"]._query(messages, **kwargs)

    store = SqliteMemoryStore(root)
    service = MemoryService(
        store,
        vectors=_vectors(store, embedding_model, router),
        selector=LlmContextSelector(query),
        evidence_source=SessionEvidenceSource(session_repository) if session_repository is not None else None,
        episode_policy=policy,
    )
    manager = MemoryManager(
        llm,
        service,
        root,
        selector_llm=selector_llm,
        episode_policy=policy,
        extract_policy=extract_policy,
        session_repository=session_repository,
        turn_recall=turn_recall,
        auto_extract=auto_extract,
    )
    holder["manager"] = manager
    return manager


def assemble_memory_service(directory: Path | None = None) -> MemoryService:
    """Store only, for the memory console. No selector and no evidence reader."""
    root = (directory or memory_dir()).expanduser().resolve()
    return MemoryService(SqliteMemoryStore(root))


def memory_tools(manager: MemoryManager):
    return build_memory_tools(manager)


def egress_guard(manager: MemoryManager) -> EgressGuard:
    """The paraphrase judge uses the same cheap side model as recall."""
    return EgressGuard(manager.service, judge=manager._side_query, unpushed=read_unpushed)


def unattended_egress_guard() -> EgressGuard:
    """The deterministic layers only, for runs without a model to spare."""
    return EgressGuard(assemble_memory_service(), unpushed=read_unpushed)


__all__ = ["assemble_memory_manager", "assemble_memory_service", "egress_guard", "memory_tools", "unattended_egress_guard"]
