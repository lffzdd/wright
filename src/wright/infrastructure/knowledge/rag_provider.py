"""可选的 RAG 检索适配器：把外部 RAGChain 适配成 KnowledgeProvider。

硬约束：import wright 不能触发 RAG 导入、模型加载或网络请求。
RAGChain 构造和 load_index 推迟到第一次 search()。
RAG 实现不在本仓库内；通过 knowledge.rag_dir / knowledge.index 设置接入
（环境变量 WRIGHT_RAG_DIR / WRIGHT_KNOWLEDGE_INDEX 仍可覆盖）。
RAGChain 的 embedding 和 reranker 调 SiliconFlow；key 由调用方从 SiliconFlow
provider 取来传入，这里不读环境变量。
"""

from __future__ import annotations

import sys
import threading
from collections.abc import Callable
from pathlib import Path

from ...domain.gateway.credentials import CredentialError
from ...domain.model.knowledge import (
    KnowledgeHit,
    KnowledgeUnavailable,
    knowledge_hit_from_search_result,
)
from ...domain.model.settings import KnowledgeSettings


def _setting_path(raw: str) -> Path | None:
    text = raw.strip()
    return Path(text).expanduser().resolve() if text else None


def knowledge_index_path(rag_dir: Path | None, index: str = "") -> Path:
    override = _setting_path(index)
    if override is not None:
        return override
    if rag_dir is not None:
        return rag_dir / "simple_index.json"
    return Path("simple_index.json").resolve()


_UNUSED_LLM_KEY = "unused"


class RagKnowledgeProvider:
    """懒加载、失败缓存的 RAG 检索适配器。"""

    def __init__(
        self,
        *,
        index_path: Path | None = None,
        retriever_type: str | None = None,
        use_reranker: bool | None = None,
        api_key: Callable[[], str],
        rag_dir: Path | None = None,
    ) -> None:
        self._rag_dir: Path | None = (
            Path(rag_dir).expanduser().resolve() if rag_dir is not None else None
        )
        self.index_path = (
            Path(index_path).expanduser().resolve()
            if index_path is not None
            else knowledge_index_path(self._rag_dir)
        )
        self.retriever_type = retriever_type or "dense"
        self.use_reranker = bool(use_reranker)
        self._api_key = api_key
        self._lock = threading.RLock()
        self._chain: object | None = None
        self._init_error: str | None = None
        self._init_attempts = 0

    @classmethod
    def from_settings(cls, knowledge: KnowledgeSettings, api_key: Callable[[], str]) -> RagKnowledgeProvider:
        """``api_key`` returns the SiliconFlow key; it raises CredentialError when there is none."""
        rag_dir = _setting_path(knowledge.rag_dir)
        return cls(
            index_path=knowledge_index_path(rag_dir, knowledge.index),
            retriever_type=knowledge.retriever,
            use_reranker=knowledge.reranker,
            api_key=api_key,
            rag_dir=rag_dir,
        )

    def search(self, query: str, top_k: int) -> list[KnowledgeHit]:
        error = self._ensure_ready()
        if error is not None:
            raise KnowledgeUnavailable(error)
        chain = self._chain
        assert chain is not None
        try:
            raw_results = self._retrieve(chain, query, top_k)
        except KnowledgeUnavailable:
            raise
        except Exception as exc:
            # 查询期网络抖动不永久禁用；只有初始化失败才缓存。
            raise KnowledgeUnavailable(
                f"Knowledge search failed: {type(exc).__name__}: {exc}"
            ) from exc
        return [knowledge_hit_from_search_result(item) for item in raw_results]

    def _ensure_ready(self) -> str | None:
        with self._lock:
            if self._init_error is not None:
                return self._init_error
            if self._chain is not None:
                return None
            self._init_attempts += 1
            try:
                self._chain = self._initialize()
            except KnowledgeUnavailable as exc:
                self._init_error = str(exc)
                return self._init_error
            except Exception as exc:
                self._init_error = (
                    f"Knowledge base initialization failed: {type(exc).__name__}: {exc}"
                )
                return self._init_error
            return None

    def _initialize(self) -> object:
        try:
            api_key = self._api_key().strip()
        except CredentialError as exc:
            raise KnowledgeUnavailable(f"knowledge_search needs the SiliconFlow embedding API: {exc}") from exc
        if not api_key:
            raise KnowledgeUnavailable(
                "knowledge_search needs the SiliconFlow embedding API: "
                "set SILICONFLOW_API_KEY in Settings > Knowledge search"
            )
        if not self.index_path.is_file():
            raise KnowledgeUnavailable(
                f"Knowledge index does not exist: {self.index_path}. "
                "Build the index in the RAG project, or point knowledge.index "
                "(WRIGHT_KNOWLEDGE_INDEX) at an existing simple_index.json."
            )
        rag_chain_cls = self._import_rag_chain()
        chain = rag_chain_cls(
            embedder_type="api",
            store_type="simple",
            retriever_type=self.retriever_type,
            use_reranker=self.use_reranker,
            query_rewrite="none",
            embedding_api_key=api_key,
            # knowledge_search 只用检索器，不调 RAGChain 的生成 LLM；
            # 给它一个占位值，不把任何真实 key 交给用不到它的客户端。
            llm_api_key=_UNUSED_LLM_KEY,
            reranker_api_key=api_key,
        )
        loaded = chain.load_index(self.index_path)
        if not loaded:
            raise KnowledgeUnavailable(
                f"Could not load the knowledge index: {self.index_path}. "
                "The file may be corrupt or empty. Rebuild the index."
            )
        return chain

    def _import_rag_chain(self):
        if self._rag_dir is None:
            raise KnowledgeUnavailable(
                "Could not import the RAG module. Set knowledge.rag_dir (WRIGHT_RAG_DIR) "
                "to a directory that contains rag_chain.py before enabling knowledge_search."
            )
        rag_dir = str(self._rag_dir)
        if rag_dir not in sys.path:
            sys.path.insert(0, rag_dir)
        try:
            from rag_chain import RAGChain
        except Exception as exc:
            raise KnowledgeUnavailable(
                "Could not import the RAG module. Check that knowledge.rag_dir points "
                f"at a directory containing rag_chain.py and that its dependencies are installed. Original error: {type(exc).__name__}: {exc}"
            ) from exc
        return RAGChain

    def _retrieve(self, chain: object, query: str, top_k: int) -> list[object]:
        hybrid = getattr(chain, "hybrid", None)
        if hybrid is not None:
            results = hybrid.search(query, top_k=top_k)
        else:
            dense = getattr(chain, "dense_retriever", None)
            if dense is None:
                raise KnowledgeUnavailable("RAGChain has no retriever")
            results = dense.search(query, top_k=top_k)
        reranker = getattr(chain, "reranker", None)
        if reranker is not None:
            results = reranker.rerank(query=query, results=results, top_n=top_k)
        if not isinstance(results, list):
            return []
        return results


__all__ = [
    "RagKnowledgeProvider",
    "knowledge_index_path",
]
