"""Find memories by meaning, beside the word match.

Off unless an embedding model is chosen, because the text of memories and the
user's question then go to that model's provider. Sensitive ones never do,
whatever the setting: they stay reachable by their words.
"""

from __future__ import annotations

import hashlib
import math
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from operator import mul

from ...core.logger import get_logger
from ...domain.gateway.embedder import IEmbedder
from ...domain.gateway.memory import IMemoryStore
from ...domain.model.memory import EpisodeRecord, Fact
from ...domain.policy.memory import find_secrets, looks_sensitive

logger = get_logger(__name__)

BATCH = 32
# After a failed call, recall goes by words alone for this long.
PAUSE_SECONDS = 300.0
MAX_TEXT_CHARS = 2_000
RRF_K = 60


class MemoryVectors:
    def __init__(
        self, store: IMemoryStore, embedder: IEmbedder, model: str, *, clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.store = store
        self.embedder = embedder
        self.model = model
        self._clock = clock
        self._paused_until = 0.0
        self._filling = threading.Lock()

    def closest(self, query: str, texts: Mapping[str, str]) -> list[str]:
        """Ids of the texts by nearness in meaning, best first. Empty when that cannot be told now.

        A few texts without a vector are sent along with the question. Many,
        as on the first use, are worked off in the background meanwhile.
        """
        if self._clock() < self._paused_until or not texts or not query.strip():
            return []
        if looks_sensitive(query) or find_secrets(query):
            return []
        query = query[:MAX_TEXT_CHARS]
        texts = {key: text[:MAX_TEXT_CHARS] for key, text in texts.items() if text.strip()}
        digests = {key: _digest(text) for key, text in texts.items()}
        try:
            known = {
                key: vector for key, (digest, vector) in self.store.list_vectors(self.model, list(texts)).items()
                if digests.get(key) == digest
            }
            missing = [key for key in texts if key not in known]
            along = missing if len(missing) < BATCH else []
            asked, *fresh = self._embed([query, *(texts[key] for key in along)])
            if along:
                known.update(zip(along, fresh, strict=True))
                self._save(along, fresh, digests)
            elif missing:
                self._fill(missing, texts, digests)
        except Exception as exc:  # any failure leaves the word match
            self._pause(exc)
            return []
        scored = sorted(
            ((sum(map(mul, asked, vector)), key) for key, vector in known.items() if len(vector) == len(asked)),
            reverse=True,
        )
        return [key for score, key in scored if score > 0]

    def _embed(self, texts: Sequence[str]) -> list[Sequence[float]]:
        vectors = self.embedder.embed_texts(texts)
        if len(vectors) != len(texts) or not all(vectors):
            raise ValueError("the embedding model returned the wrong number of vectors")
        return [_unit(vector) for vector in vectors]

    def _save(self, keys: Sequence[str], vectors: Sequence[Sequence[float]], digests: Mapping[str, str]) -> None:
        with self.store.transaction():
            # Part of a text may have been forgotten while its vector was being computed.
            self.store.save_vectors(self.model, {
                key: (digests[key], vector) for key, vector in zip(keys, vectors, strict=True)
                if self._digest_now(key) == digests[key]
            })

    def _digest_now(self, key: str) -> str:
        fact, episode = self.store.get_fact(key), self.store.get_episode(key)
        text = embedded_texts([fact] if fact else (), [episode] if episode else ()).get(key, "")
        return _digest(text[:MAX_TEXT_CHARS])

    def _pause(self, exc: Exception) -> None:
        self._paused_until = self._clock() + PAUSE_SECONDS
        logger.warning("memory embeddings paused for %ds: %s", int(PAUSE_SECONDS), exc)

    def _fill(self, keys: Sequence[str], texts: Mapping[str, str], digests: Mapping[str, str]) -> None:
        if not self._filling.acquire(blocking=False):
            return

        def work() -> None:
            try:
                for start in range(0, len(keys), BATCH):
                    batch = keys[start:start + BATCH]
                    self._save(batch, self._embed([texts[key] for key in batch]), digests)
            except Exception as exc:
                self._pause(exc)
            finally:
                self._filling.release()

        threading.Thread(target=work, name="wright-memory-vectors", daemon=True).start()


def fuse(*rankings: Sequence[str]) -> list[str]:
    """Reciprocal rank fusion: what several lists place high comes first."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for place, key in enumerate(ranking, 1):
            scores[key] = scores.get(key, 0.0) + 1 / (RRF_K + place)
    return sorted(scores, key=lambda key: scores[key], reverse=True)


def embedded_texts(facts: Sequence[Fact], episodes: Sequence[EpisodeRecord]) -> dict[str, str]:
    """What is embedded of each memory. One with sensitive text is left out and never sent."""
    texts = {
        fact.id: f"{fact.content} {fact.why}".strip() for fact in facts
        if fact.sensitivity != "sensitive" and not looks_sensitive(f"{fact.content} {fact.why}")
    }
    for episode in episodes:
        parts = [episode.goal, *(item.text for item in episode.lessons), episode.outcome]
        text = "\n".join(part for part in parts if part)
        if not looks_sensitive(text):
            texts[episode.id] = text
    return texts


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _unit(vector: Sequence[float]) -> list[float]:
    """Scaled to length one, so that comparing two is a sum of products."""
    size = math.sqrt(sum(value * value for value in vector))
    return [value / size for value in vector] if size else list(vector)


__all__ = ["MemoryVectors", "embedded_texts", "fuse"]
