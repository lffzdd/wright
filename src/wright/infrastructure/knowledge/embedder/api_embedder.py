"""Dense vectors from an OpenAI-compatible ``/embeddings`` endpoint."""

from __future__ import annotations

from collections.abc import Sequence

from ....core.lazy_import import lazy_module
from ....domain.gateway.embedder import IEmbedder
from ....domain.model.knowledge import KnowledgeUnavailable

# Loaded by the first request sent from here.
httpx = lazy_module("httpx")


class ApiEmbedder(IEmbedder):
    """Posts to ``{base_url}/embeddings``; the caller picks the provider, key and model."""

    def __init__(self, *, base_url: str, api_key: str, model: str, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        """Compute embeddings for a batch of text chunks."""
        if not texts:
            return []
        if not self.api_key:
            raise KnowledgeUnavailable("Missing embedding API key")

        url = f"{self.base_url}/embeddings"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "input": list(texts),
        }

        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(url, json=payload, headers=headers)
                if resp.status_code != 200:
                    raise KnowledgeUnavailable(
                        f"Embedding API request failed (HTTP {resp.status_code}): {resp.text[:300]}"
                    )
                data = resp.json()
        except KnowledgeUnavailable:
            raise
        except Exception as exc:
            raise KnowledgeUnavailable(f"Embedding API request failed: {type(exc).__name__}: {exc}") from exc

        items = data.get("data", [])
        # Sort by index to maintain original order
        items_sorted = sorted(items, key=lambda x: x.get("index", 0))
        return [item.get("embedding", []) for item in items_sorted]

    def embed_query(self, text: str) -> list[float]:
        """Compute embedding for a single query."""
        results = self.embed_texts([text])
        if not results:
            raise KnowledgeUnavailable("Embedding API returned no vectors")
        return results[0]


__all__ = ["ApiEmbedder"]
