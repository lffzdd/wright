"""Domain gateways (Ports) defining dependency inversion contracts."""

from __future__ import annotations

from .embedder import IEmbedder
from .knowledge_provider import KnowledgeProvider
from .knowledge_store import KnowledgeStore
from .llm_gateway import ILLMGateway, ILLMProvider, LLMProvider
from .memory import IEgressGuard, IMemoryStore
from .session_repository import ISessionRepository, IStorageGateway, SessionRepository
from .tool_executor import IToolExecutor

__all__ = [
    "IEgressGuard",
    "IEmbedder",
    "ILLMGateway",
    "ILLMProvider",
    "IMemoryStore",
    "ISessionRepository",
    "IStorageGateway",
    "IToolExecutor",
    "KnowledgeProvider",
    "KnowledgeStore",
    "LLMProvider",
    "SessionRepository",
]
