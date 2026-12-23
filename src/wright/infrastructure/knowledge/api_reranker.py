"""Rerank through an OpenAI-style ``/rerank`` endpoint (SiliconFlow, Jina, Cohere-compatible)."""

from __future__ import annotations

from collections.abc import Sequence

from ...core.lazy_import import lazy_module
from ...domain.model.knowledge import KnowledgeUnavailable

# Loaded by the first request sent from here.
httpx = lazy_module("httpx")


class ApiReranker:
    """Posts ``{model, query, documents}`` and reads ``results[].index`` / ``relevance_score``."""

    def __init__(self, *, base_url: str, api_key: str, model: str, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def rerank(self, query: str, documents: Sequence[str]) -> list[tuple[int, float]]:
        if not documents:
            return []
        payload = {
            "model": self.model, "query": query, "documents": list(documents),
            "top_n": len(documents), "return_documents": False,
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.post(f"{self.base_url}/rerank", json=payload, headers=headers)
            if response.status_code != 200:
                raise KnowledgeUnavailable(f"Rerank request failed (HTTP {response.status_code}): {response.text[:300]}")
            results = response.json().get("results", [])
            scored = [(int(item["index"]), float(item["relevance_score"])) for item in results]
        except KnowledgeUnavailable:
            raise
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise KnowledgeUnavailable(f"Rerank request failed: {type(exc).__name__}: {exc}") from exc
        valid = [(index, score) for index, score in scored if 0 <= index < len(documents)]
        return sorted(valid, key=lambda item: item[1], reverse=True)


__all__ = ["ApiReranker"]
