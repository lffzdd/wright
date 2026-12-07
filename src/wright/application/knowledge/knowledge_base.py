"""KnowledgeBase: index a project's documents and search them.

``knowledge.paths`` names files and folders inside the project. With a
``watch``, a search re-checks them only after a change was seen, plus a full
check every ``SAFETY_INTERVAL`` seconds for anything the watcher missed;
without one (or once watching stops) it checks at most every
``refresh_interval`` seconds. A check is incremental: a file whose size and mtime are unchanged is skipped, a changed one
is hashed and re-chunked only when its content differs, and a file that is
gone leaves the index. Any UTF-8 text file counts, and formats an extractor
reads (PDF); other binary files, text files over ``MAX_FILE_BYTES``, hidden
folders and dependency/build folders do not. Passages follow each file's
structure (see ``chunking``).

Without an embedding model the search is keyword-only (FTS5 with BM25). With
one, chunks are embedded in batches when indexed, and keyword and vector
results are merged by reciprocal rank fusion. Changing the model re-embeds
every document.

A rerank model, when set, reorders the best ``RERANK_POOL`` candidates and
its relevance becomes the hit's score; if it fails, it pauses like the
embeddings and the merged ranking stands.

When the embedding API fails, vectors pause for ``EMBED_PAUSE`` seconds and
search falls back to keywords, saying so in ``search_note()``. Documents
indexed meanwhile have no vectors, so the index is marked incomplete and
re-embedded once the API answers again; until then vector search stays off
rather than ranking only the documents that happen to have vectors.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from ...core.logger import get_logger
from ...domain.gateway.document_text import DocumentTextExtractor
from ...domain.gateway.embedder import IEmbedder
from ...domain.gateway.knowledge_store import KnowledgeStore
from ...domain.gateway.path_watch import PathWatch
from ...domain.gateway.reranker import IReranker
from ...domain.model.knowledge import KnowledgeChunk, KnowledgeHit, StoredDocument
from .chunking import chunk_document

logger = get_logger(__name__)

MAX_FILE_BYTES = 1_000_000
# Extracted formats such as PDF carry far less text per byte.
MAX_EXTRACTED_BYTES = 30_000_000
MAX_FILES = 5_000
EMBED_BATCH = 32
RRF_K = 60
EMBED_PAUSE = 300.0
RERANK_POOL = 20
SAFETY_INTERVAL = 300.0
_SKIPPED_DIRS = frozenset({
    "node_modules", "__pycache__", "dist", "build", "target", "venv", ".venv", "site-packages",
})
_MODEL_KEY = "embedding_model"
_SKIPPED_KEY = "skipped_files"


@dataclass(frozen=True)
class SourceStatus:
    """One ``knowledge.paths`` entry as resolved against the project."""

    entry: str
    path: str
    ok: bool
    reason: str = ""


@dataclass
class RefreshReport:
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    unchanged: int = 0
    # Files under knowledge.paths left out of the index, with why: too_large, binary, unreadable.
    skipped: list[tuple[str, str]] = field(default_factory=list)
    truncated: bool = False

    def as_dict(self) -> dict[str, object]:
        return {
            "added": self.added, "updated": self.updated, "removed": self.removed,
            "unchanged": self.unchanged, "truncated": self.truncated,
            "skipped": [{"path": path, "reason": reason} for path, reason in self.skipped],
        }


def skipped_files(store: KnowledgeStore) -> list[tuple[str, str]]:
    """What the last refresh left out of the index, and why."""
    try:
        items = json.loads(store.get_meta(_SKIPPED_KEY) or "[]")
        return [(str(path), str(reason)) for path, reason in items]
    except (ValueError, TypeError):
        return []


def resolve_sources(root: Path, entries: Sequence[str]) -> list[SourceStatus]:
    """Each entry resolved against ``root``; entries outside the project are refused."""
    root = root.resolve()
    statuses: list[SourceStatus] = []
    for entry in entries:
        text = entry.strip()
        if not text:
            continue
        path = Path(text).expanduser()
        path = (path if path.is_absolute() else root / path).resolve()
        if not path.is_relative_to(root):
            statuses.append(SourceStatus(text, str(path), False, "outside_project"))
        elif not path.exists():
            statuses.append(SourceStatus(text, str(path), False, "missing"))
        else:
            statuses.append(SourceStatus(text, str(path), True))
    return statuses


class KnowledgeBase:
    """Implements ``KnowledgeProvider`` over a ``KnowledgeStore``."""

    def __init__(
        self,
        store: KnowledgeStore,
        root: Path,
        paths: Sequence[str],
        *,
        embedder: IEmbedder | None = None,
        embedding_model: str = "",
        embedding_problem: str = "",
        extractors: Sequence[DocumentTextExtractor] = (),
        reranker: IReranker | None = None,
        rerank_problem: str = "",
        watch: PathWatch | None = None,
        chunk_size: int = 1_200,
        chunk_overlap: int = 150,
        refresh_interval: float = 10.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.store = store
        self.root = root.resolve()
        self.paths = tuple(paths)
        self.embedder = embedder
        self.embedding_model = embedding_model if embedder is not None else ""
        # Why a configured embedding model is not in use (no key, unknown provider).
        self.embedding_problem = embedding_problem
        self.extractors = {suffix: extractor for extractor in extractors for suffix in extractor.suffixes}
        self.reranker = reranker
        self.rerank_problem = rerank_problem
        self._rerank_paused_until = 0.0
        self._rerank_error = ""
        self._watch = watch
        self._watching = False
        self._changed = True
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.refresh_interval = refresh_interval
        self._clock = clock
        self._last_refresh: float | None = None
        self._lock = threading.Lock()
        self._vectors_paused_until = 0.0
        self._vector_error = ""
        self._note = ""
        self.last_mode = "keyword"
        self.last_reranked = False

    def sources(self) -> list[SourceStatus]:
        return resolve_sources(self.root, self.paths)

    def refresh(self) -> RefreshReport:
        """Bring the index in line with the files; returns what changed."""
        with self._lock:
            # Cleared first, so a change seen while this runs makes the next search look again.
            self._changed = False
            report = self._refresh()
            self._last_refresh = self._clock()
            return report

    def rebuild(self) -> RefreshReport:
        """Drop the index and build it again from the files, re-embedding everything."""
        with self._lock:
            self.store.remove_documents(list(self.store.documents()))
            self.store.set_meta(_MODEL_KEY, "")
            report = self._refresh()
            self._last_refresh = self._clock()
            return report

    def search(self, query: str, top_k: int = 3) -> list[KnowledgeHit]:
        text = query.strip()
        if not text:
            return []
        if self._refresh_due():
            self.refresh()
        pool = max(top_k * 4, 20)
        keyword = self.store.keyword_search(text, pool)
        query_vector = self._query_vector(text)
        if query_vector is None:
            ranked = keyword
        else:
            ranked = _fuse([keyword, self.store.vector_search(query_vector, pool)])
        self.last_mode = "keyword" if query_vector is None else "hybrid"
        notes = [self._fallback_note() if query_vector is None else ""]
        self.last_reranked = False
        ranked, rerank_note = self._rerank(text, ranked)
        notes.append(rerank_note)
        self._note = " ".join(note for note in notes if note)
        totals = self.store.chunk_counts()
        return [
            KnowledgeHit(
                content=chunk.content, score=round(score, 6), source=chunk.path, line=chunk.line,
                chunk_index=chunk.index, chunk_total=totals.get(chunk.path),
            )
            for chunk, score in ranked[:top_k]
        ]

    def watching(self) -> bool:
        return self._watching

    def _on_change(self, stopped: bool) -> None:
        self._changed = True
        if stopped:
            self._watching = False

    def _refresh_due(self) -> bool:
        with self._lock:
            if self._last_refresh is None:
                if self._watch is not None:
                    roots = [Path(source.path) for source in self.sources() if source.ok]
                    self._watching = self._watch(roots, self._on_change)
                return True
            elapsed = self._clock() - self._last_refresh
            if self._watching:
                return self._changed or elapsed >= SAFETY_INTERVAL
            return elapsed >= self.refresh_interval

    def search_note(self) -> str:
        """Why the last search used keywords only although an embedding model is set; empty otherwise."""
        return self._note

    def vectors_ready(self) -> bool:
        """Whether every indexed chunk carries a vector from the current model."""
        return self.embedder is not None and self.store.get_meta(_MODEL_KEY) == self.embedding_model

    def _embedding_live(self) -> bool:
        return self.embedder is not None and self._clock() >= self._vectors_paused_until

    def _pause_vectors(self, exc: Exception) -> None:
        self._vectors_paused_until = self._clock() + EMBED_PAUSE
        self._vector_error = str(exc) or type(exc).__name__
        logger.warning("knowledge embeddings paused for %ds: %s", int(EMBED_PAUSE), self._vector_error)

    def _query_vector(self, text: str) -> Sequence[float] | None:
        if not self._embedding_live() or not self.vectors_ready():
            return None
        try:
            return self.embedder.embed_query(text)  # type: ignore[union-attr]
        except Exception as exc:  # any API failure falls back to keywords
            self._pause_vectors(exc)
            return None

    def _rerank(
        self, query: str, ranked: list[tuple[KnowledgeChunk, float]],
    ) -> tuple[list[tuple[KnowledgeChunk, float]], str]:
        """The best candidates in the rerank model's order, or as they were with why."""
        if self.reranker is None:
            note = f"Rerank is off: {self.rerank_problem}" if self.rerank_problem else ""
            return ranked, note
        if self._clock() < self._rerank_paused_until:
            return ranked, f"Rerank is paused after an error ({self._rerank_error})."
        pool = ranked[:RERANK_POOL]
        if len(pool) < 2:
            return ranked, ""
        try:
            order = self.reranker.rerank(query, [chunk.content for chunk, _score in pool])
        except Exception as exc:  # any API failure keeps the merged ranking
            self._rerank_paused_until = self._clock() + EMBED_PAUSE
            self._rerank_error = str(exc) or type(exc).__name__
            logger.warning("knowledge rerank paused for %ds: %s", int(EMBED_PAUSE), self._rerank_error)
            return ranked, f"Rerank is paused after an error ({self._rerank_error})."
        reordered = [(pool[index][0], score) for index, score in order]
        placed = {index for index, _score in order}
        # Candidates the model left out keep their order after the ones it scored.
        rest = [item for index, item in enumerate(pool) if index not in placed]
        self.last_reranked = True
        return reordered + rest + ranked[RERANK_POOL:], ""

    def _fallback_note(self) -> str:
        if self.embedder is None:
            return f"Vector search is off: {self.embedding_problem} Keyword results only." if self.embedding_problem else ""
        if self._vector_error and not self._embedding_live():
            return f"Vector search is paused after an embedding error ({self._vector_error}). Keyword results only."
        return "Vector search is not ready until the index is embedded. Keyword results only."

    def _refresh(self) -> RefreshReport:
        report = RefreshReport()
        stored = self.store.documents()
        complete = self.store.get_meta(_MODEL_KEY) == self.embedding_model
        # Without a model, a leftover model mark means vectors to strip; with one, missing vectors to add.
        reembed = not complete and (self.embedder is None or self._embedding_live())
        missing_vectors = False
        seen: set[str] = set()
        for path in self._files(report):
            relative = path.relative_to(self.root).as_posix()
            seen.add(relative)
            try:
                stat = path.stat()
            except OSError:
                report.skipped.append((relative, "unreadable"))
                continue
            extractor = self.extractors.get(path.suffix.lower())
            if stat.st_size > (MAX_EXTRACTED_BYTES if extractor else MAX_FILE_BYTES):
                report.skipped.append((relative, "too_large"))
                continue
            previous = stored.get(relative)
            if (
                previous is not None and not reembed
                and previous.size == stat.st_size and previous.mtime_ns == stat.st_mtime_ns
            ):
                report.unchanged += 1
                continue
            try:
                data = path.read_bytes()
            except OSError:
                report.skipped.append((relative, "unreadable"))
                continue
            text = _text(data) if extractor is None else _extracted(extractor, data)
            if text is None:
                report.skipped.append((relative, "binary" if extractor is None else "unreadable"))
                continue
            digest = hashlib.sha256(data).hexdigest()
            document = StoredDocument(relative, digest, stat.st_size, stat.st_mtime_ns)
            if previous is not None and previous.hash == digest and not reembed:
                self.store.touch_document(document)
                report.unchanged += 1
                continue
            chunks = self._chunks(relative, text, lines=extractor is None)
            if self.embedder is not None and any(not chunk.embedding for chunk in chunks):
                missing_vectors = True
            self.store.put_document(document, chunks)
            (report.updated if previous is not None else report.added).append(relative)
        indexed = {relative for relative, _reason in report.skipped}
        gone = sorted(set(stored) - (seen - indexed))
        self.store.remove_documents(gone)
        report.removed = gone
        self.store.set_meta(_SKIPPED_KEY, json.dumps(report.skipped))
        if missing_vectors:
            # Re-embed everything once the API answers again.
            if self.store.get_meta(_MODEL_KEY):
                self.store.set_meta(_MODEL_KEY, "")
        elif reembed:
            self.store.set_meta(_MODEL_KEY, self.embedding_model)
        if report.added or report.updated or report.removed:
            logger.info(
                "knowledge index: %d added, %d updated, %d removed",
                len(report.added), len(report.updated), len(report.removed),
            )
        return report

    def _files(self, report: RefreshReport) -> Iterator[Path]:
        count = 0
        seen: set[Path] = set()
        for source in self.sources():
            if not source.ok:
                continue
            for path in _walk(Path(source.path)):
                if path in seen:
                    continue
                seen.add(path)
                if count >= MAX_FILES:
                    report.truncated = True
                    return
                count += 1
                yield path

    def _chunks(self, relative: str, text: str, *, lines: bool = True) -> list[KnowledgeChunk]:
        """Passages with their start lines; extracted text (PDF) has no source lines to point at."""
        suffix = Path(relative).suffix if lines else ""
        passages = chunk_document(suffix, text, self.chunk_size, self.chunk_overlap)
        pieces = [passage.text for passage in passages]
        starts = [passage.line if lines else None for passage in passages]
        vectors: list[Sequence[float]] = [()] * len(pieces)
        if self.embedder is not None and pieces and self._embedding_live():
            try:
                embedded: list[Sequence[float]] = []
                for start in range(0, len(pieces), EMBED_BATCH):
                    embedded.extend(self.embedder.embed_texts(pieces[start:start + EMBED_BATCH]))
                if len(embedded) != len(pieces):
                    raise ValueError(f"expected {len(pieces)} vectors, got {len(embedded)}")
                vectors = embedded
            except Exception as exc:  # the text is still worth indexing for keywords
                self._pause_vectors(exc)
        return [
            KnowledgeChunk(relative, index, piece, line, tuple(vector))
            for index, (piece, line, vector) in enumerate(zip(pieces, starts, vectors, strict=True))
        ]


def _walk(path: Path) -> Iterator[Path]:
    if path.is_file():
        yield path
        return
    for directory, folders, files in os.walk(path):
        folders[:] = sorted(name for name in folders if not name.startswith(".") and name not in _SKIPPED_DIRS)
        for name in sorted(files):
            if name.startswith("."):
                continue
            candidate = Path(directory) / name
            if candidate.is_file():
                yield candidate


def _text(data: bytes) -> str | None:
    """The file as text, or None for binary content."""
    if b"\x00" in data[:8_192]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _extracted(extractor: DocumentTextExtractor, data: bytes) -> str | None:
    try:
        return extractor.extract(data) or None
    except ValueError as exc:
        logger.info("knowledge: could not extract text: %s", exc)
        return None


def _fuse(rankings: Sequence[Sequence[tuple[KnowledgeChunk, float]]]) -> list[tuple[KnowledgeChunk, float]]:
    """Reciprocal rank fusion: each list adds 1 / (RRF_K + rank) to a chunk's score."""
    scores: dict[tuple[str, int], float] = {}
    chunks: dict[tuple[str, int], KnowledgeChunk] = {}
    for ranking in rankings:
        for rank, (chunk, _score) in enumerate(ranking, 1):
            key = (chunk.path, chunk.index)
            chunks.setdefault(key, chunk)
            scores[key] = scores.get(key, 0.0) + 1 / (RRF_K + rank)
    ordered = sorted(scores, key=lambda key: scores[key], reverse=True)
    return [(chunks[key], scores[key]) for key in ordered]


__all__ = ["KnowledgeBase", "RefreshReport", "SourceStatus", "resolve_sources", "skipped_files"]
