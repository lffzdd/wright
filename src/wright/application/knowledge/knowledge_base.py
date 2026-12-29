"""KnowledgeBase: index documents and search them.

``knowledge.paths`` names files and folders inside the project; ``sources``
gives any others, such as what the person added. With a ``watch``, a search
re-checks them only after a change was seen, plus a full check every
``SAFETY_INTERVAL`` seconds for anything the watcher missed; without one (or
once watching stops) it checks at most every ``refresh_interval`` seconds. A
check is incremental: a file whose size and mtime are unchanged is skipped, a
changed one is hashed and re-chunked only when its content differs, and a file
that is gone leaves the index. Any UTF-8 text file counts, and formats an
extractor reads (PDF, Word, HTML); other binary files, text files over
``MAX_FILE_BYTES``, hidden folders and dependency/build folders do not.
Passages follow each file's structure (see ``chunking``).

Without an embedding model the search is keyword-only (FTS5 with BM25). With
one, chunks are embedded in batches when indexed, and keyword and vector
results are merged by reciprocal rank fusion. Each document remembers the model
of its vectors, so work that was cut short goes on where it stopped, and
changing the model re-embeds the rest.

``shared`` is a second base, with the documents of all projects. Its candidates
are merged with this one's before anything is ranked further.

A rerank model, when set, reorders the best ``RERANK_POOL`` candidates and
its relevance becomes the hit's score; if it fails, it pauses like the
embeddings and the merged ranking stands.

When the embedding API fails, vectors pause for ``EMBED_PAUSE`` seconds and
search falls back to keywords, saying so in ``search_note()``. Vector search
stays off until every document has vectors, rather than ranking only those
that happen to have them.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from bisect import bisect_right
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from ...core.logger import get_logger
from ...domain.gateway.document_text import DocumentTextExtractor
from ...domain.gateway.embedder import IEmbedder
from ...domain.gateway.knowledge_store import KnowledgeStore
from ...domain.gateway.path_watch import PathWatch
from ...domain.gateway.reranker import IReranker
from ...domain.model.knowledge import (
    EVERYWHERE_SCOPE,
    PROJECT_SCOPE,
    KnowledgeChunk,
    KnowledgeHit,
    KnowledgeSource,
    StoredDocument,
)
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
# How long a search waits for another one, or the settings page, to finish indexing.
BUSY_WAIT = 20.0
_SKIPPED_DIRS = frozenset({
    "node_modules", "__pycache__", "dist", "build", "target", "venv", ".venv", "site-packages",
})
_SKIPPED_KEY = "skipped_files"
_CHECKED_KEY = "checked_sources"
_TRUNCATED_KEY = "truncated"
_PAGE = re.compile(r"\[page (\d+)\]")
Progress = Callable[[int, int], None]


@dataclass
class RefreshReport:
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    unchanged: int = 0
    # Files under knowledge.paths left out of the index, with why: too_large, binary, no_text, unreadable.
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
    return [(path, reason) for path, (reason, _stat) in _skipped(store).items()]


def _skipped(store: KnowledgeStore) -> dict[str, tuple[str, list[int]]]:
    try:
        return {str(path): (str(reason), stat) for path, reason, *stat in json.loads(store.get_meta(_SKIPPED_KEY) or "[]")}
    except (ValueError, TypeError):
        return {}


def checked_sources(store: KnowledgeStore) -> set[str]:
    """The sources that were gone through completely at least once."""
    return set(json.loads(store.get_meta(_CHECKED_KEY) or "[]"))


def was_truncated(store: KnowledgeStore) -> bool:
    """Whether there were more than ``MAX_FILES`` files."""
    return bool(store.get_meta(_TRUNCATED_KEY))


def resolve_sources(root: Path, entries: Sequence[str]) -> list[KnowledgeSource]:
    """Each entry resolved against ``root``; entries outside the project are refused."""
    root = root.resolve()
    sources: list[KnowledgeSource] = []
    for entry in entries:
        text = entry.strip()
        if not text:
            continue
        path = Path(text).expanduser()
        path = (path if path.is_absolute() else root / path).resolve()
        inside = path.is_relative_to(root)
        reason = "" if inside else "outside_project"
        if inside and not path.exists():
            reason = "missing"
        key = path.relative_to(root).as_posix() if inside else ""
        sources.append(KnowledgeSource(text, str(path), not reason, reason, "" if key == "." else key, f"setting:{text}"))
    return sources


@dataclass(frozen=True)
class _Candidate:
    base: KnowledgeBase
    chunk: KnowledgeChunk
    score: float
    methods: tuple[str, ...]


class _Kept:
    """A knowledge base of which only some sources are searched."""

    def __init__(self, base: KnowledgeBase, sources: Sequence[str]) -> None:
        self._base, self._sources, self._note = base, tuple(sources), ""

    def search(self, query: str, top_k: int = 3) -> list[KnowledgeHit]:
        hits = self._base.search(query, top_k, self._sources)
        self._note = self._base.search_note()
        return hits

    def search_note(self) -> str:
        return self._note


class KnowledgeBase:
    """Implements ``KnowledgeProvider`` over a ``KnowledgeStore``."""

    def __init__(
        self,
        store: KnowledgeStore,
        root: Path,
        paths: Sequence[str] = (),
        *,
        sources: Callable[[], Iterable[KnowledgeSource]] | None = None,
        shared: KnowledgeBase | None = None,
        lock: threading.Lock | None = None,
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
        self._more_sources = sources
        self.shared = shared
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
        self._seen_sources: tuple[tuple[str, str], ...] = ()
        # Given when several bases write the same index.
        self._lock = lock or threading.Lock()
        self._vectors_paused_until = 0.0
        self._vector_error = ""
        self._note = ""
        self.last_mode = "keyword"
        self.last_reranked = False

    def sources(self) -> list[KnowledgeSource]:
        more = self._more_sources() if self._more_sources is not None else ()
        return [*resolve_sources(self.root, self.paths), *more]

    def refresh(self, progress: Progress | None = None) -> RefreshReport:
        """Bring the index in line with the files; returns what changed."""
        with self._lock:
            return self._refresh_now(progress)

    def rebuild(self, progress: Progress | None = None) -> RefreshReport:
        """Drop the index and build it again from the files, re-embedding everything."""
        with self._lock:
            self.store.remove_documents(list(self.store.documents()))
            self.store.set_meta(_SKIPPED_KEY, "[]")
            self.store.set_meta(_CHECKED_KEY, "[]")
            return self._refresh_now(progress)

    def _refresh_now(self, progress: Progress | None = None) -> RefreshReport:
        # Cleared first, so a change seen while this runs makes the next search look again.
        self._changed = False
        self._refresh_due()  # notes the sources, and watches them
        report = self._refresh(progress)
        self._last_refresh = self._clock()
        return report

    def _update(self) -> bool:
        """Refresh when it is time to; False when another run is still at it."""
        if not self._refresh_due():
            return True
        if not self._lock.acquire(timeout=BUSY_WAIT):
            return False
        try:
            if self._refresh_due():
                self._refresh_now()
            return True
        finally:
            self._lock.release()

    def only(self, sources: Sequence[str]) -> _Kept:
        return _Kept(self, sources)

    def _within(self, chosen: Sequence[str]) -> dict[KnowledgeBase, list[str] | None]:
        """The indexes to search, each with the keys to stay inside."""
        scopes = {PROJECT_SCOPE: self} if self.shared is None else {PROJECT_SCOPE: self, EVERYWHERE_SCOPE: self.shared}
        if not chosen:
            return dict.fromkeys(scopes.values())
        found = {
            base: [source.key for source in base.sources() if source.ok and f"{scope}:{source.id}" in chosen]
            for scope, base in scopes.items()
        }
        return {base: keys for base, keys in found.items() if keys}

    def search(self, query: str, top_k: int = 3, sources: Sequence[str] = ()) -> list[KnowledgeHit]:
        """``sources``: look only in these; without any, in all of them."""
        text = query.strip()
        if not text:
            return []
        within = self._within(sources)
        bases = list(within)
        if not bases:
            self._note = "None of the documents chosen for this work are here, so nothing was searched."
            return []
        behind = [base for base in bases if not base._update()]
        pool = max(top_k * 4, 20)
        rankings = [("keyword", [(base, *found) for found in base.store.keyword_search(text, pool, within[base])]) for base in bases]
        query_vector = self._query_vector(text, bases)
        if query_vector is not None:
            # One scale for all, unlike keyword scores.
            near = [(base, *found) for base in bases for found in base.store.vector_search(query_vector, pool, within[base])]
            rankings.append(("vector", sorted(near, key=lambda item: item[2], reverse=True)[:pool]))
        self.last_mode = "keyword" if query_vector is None else "hybrid"
        ranked, rerank_note = self._rerank(text, _fuse([ranking for ranking in rankings if ranking[1]]))
        notes = [
            "Some documents are still being processed, so results may be missing." if behind else "",
            self._fallback_note(bases) if query_vector is None else "", rerank_note,
        ]
        self._note = " ".join(note for note in notes if note)
        totals = {base: base.store.chunk_counts() for base in bases}
        return [
            KnowledgeHit(
                content=found.chunk.content, score=round(found.score, 6), source=found.chunk.path, line=found.chunk.line,
                chunk_index=found.chunk.index, chunk_total=totals[found.base].get(found.chunk.path),
                page=found.chunk.page, methods=found.methods,
            )
            for found in ranked[:top_k]
        ]

    def watching(self) -> bool:
        return self._watching

    def _on_change(self, stopped: bool) -> None:
        self._changed = True
        if stopped:
            self._watching = False

    def _refresh_due(self) -> bool:
        sources = [source for source in self.sources() if source.ok]
        seen = tuple((source.key, source.path) for source in sources)
        if seen != self._seen_sources or self._last_refresh is None:
            if self._watch is not None and (seen != self._seen_sources or not self._watching):
                self._watching = self._watch([Path(source.path) for source in sources], self._on_change)
            self._seen_sources = seen
            self._last_refresh = None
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
        return self.embedder is not None and self.store.models() <= {self.embedding_model}

    def _embedding_live(self) -> bool:
        return self.embedder is not None and self._clock() >= self._vectors_paused_until

    def _pause_vectors(self, exc: Exception) -> None:
        self._vectors_paused_until = self._clock() + EMBED_PAUSE
        self._vector_error = str(exc) or type(exc).__name__
        logger.warning("knowledge embeddings paused for %ds: %s", int(EMBED_PAUSE), self._vector_error)

    def _query_vector(self, text: str, bases: Sequence[KnowledgeBase]) -> Sequence[float] | None:
        if not all(base._embedding_live() and base.vectors_ready() for base in bases):
            return None
        try:
            return self.embedder.embed_query(text)  # type: ignore[union-attr]
        except Exception as exc:  # any API failure falls back to keywords
            self._pause_vectors(exc)
            return None

    def _rerank(self, query: str, ranked: list[_Candidate]) -> tuple[list[_Candidate], str]:
        """The best candidates in the rerank model's order, or as they were with why."""
        self.last_reranked = False
        if self.reranker is None:
            note = f"Rerank is off: {self.rerank_problem}" if self.rerank_problem else ""
            return ranked, note
        if self._clock() < self._rerank_paused_until:
            return ranked, f"Rerank is paused after an error ({self._rerank_error})."
        pool = ranked[:RERANK_POOL]
        if len(pool) < 2:
            return ranked, ""
        try:
            order = self.reranker.rerank(query, [found.chunk.content for found in pool])
        except Exception as exc:  # any API failure keeps the merged ranking
            self._rerank_paused_until = self._clock() + EMBED_PAUSE
            self._rerank_error = str(exc) or type(exc).__name__
            logger.warning("knowledge rerank paused for %ds: %s", int(EMBED_PAUSE), self._rerank_error)
            return ranked, f"Rerank is paused after an error ({self._rerank_error})."
        reordered = [replace(pool[index], score=score) for index, score in order]
        placed = {index for index, _score in order}
        # Candidates the model left out keep their order after the ones it scored.
        rest = [found for index, found in enumerate(pool) if index not in placed]
        self.last_reranked = True
        return reordered + rest + ranked[RERANK_POOL:], ""

    def _fallback_note(self, bases: Sequence[KnowledgeBase]) -> str:
        if self.embedder is None:
            return f"Vector search is off: {self.embedding_problem} Keyword results only." if self.embedding_problem else ""
        for base in bases:
            if base._vector_error and not base._embedding_live():
                return f"Vector search is paused after an embedding error ({base._vector_error}). Keyword results only."
        return "Vector search is not ready until the index is embedded. Keyword results only."

    def _refresh(self, progress: Progress | None = None) -> RefreshReport:
        report = RefreshReport()
        stored = self.store.documents()
        skipped = _skipped(self.store)
        left_out: dict[str, tuple[str, list[int]]] = {}
        sources = self.sources()
        files = list(self._files(sources, report))
        writer = _Writer(self)
        for number, (path, key) in enumerate(files):
            if progress is not None:
                progress(number, len(files))
            try:
                stat = path.stat()
            except OSError:
                left_out[key] = ("unreadable", [])
                continue
            seen = [stat.st_size, stat.st_mtime_ns]
            if key in skipped and skipped[key][1] == seen:
                left_out[key] = skipped[key]
                continue
            extractor = self.extractors.get(path.suffix.lower())
            if stat.st_size > (MAX_EXTRACTED_BYTES if extractor else MAX_FILE_BYTES):
                left_out[key] = ("too_large", seen)
                continue
            previous = stored.get(key)
            # Vectors of another model stay unused, and in place in case the person goes back to it.
            stale = previous is not None and self._embedding_live() and previous.model != self.embedding_model
            if previous is not None and not stale and [previous.size, previous.mtime_ns] == seen:
                report.unchanged += 1
                continue
            try:
                data = path.read_bytes()
            except OSError:
                left_out[key] = ("unreadable", [])
                continue
            text, reason = _text(data) if extractor is None else _extracted(extractor, data)
            if reason:
                left_out[key] = (reason, seen)
                continue
            digest = hashlib.sha256(data).hexdigest()
            document = StoredDocument(key, digest, stat.st_size, stat.st_mtime_ns)
            if previous is not None and previous.hash == digest and not stale:
                self.store.touch_document(document)
                report.unchanged += 1
                continue
            writer.add(document, self._chunks(path, key, text, extractor))
            (report.updated if previous is not None else report.added).append(key)
        writer.flush()
        report.skipped = [(key, reason) for key, (reason, _stat) in left_out.items()]
        report.removed = sorted(set(stored) - ({key for _path, key in files} - set(left_out)))
        self.store.remove_documents(report.removed)
        self.store.set_meta(_SKIPPED_KEY, json.dumps([[key, reason, *seen] for key, (reason, seen) in left_out.items()]))
        self.store.set_meta(_CHECKED_KEY, json.dumps([source.id for source in sources if source.ok]))
        self.store.set_meta(_TRUNCATED_KEY, "yes" if report.truncated else "")
        if report.added or report.updated or report.removed:
            logger.info(
                "knowledge index: %d added, %d updated, %d removed",
                len(report.added), len(report.updated), len(report.removed),
            )
        return report

    def _files(self, sources: Sequence[KnowledgeSource], report: RefreshReport) -> Iterator[tuple[Path, str]]:
        """Each file once, with the name it is stored under."""
        seen: set[Path] = set()
        for source in sources:
            if not source.ok:
                continue
            top = Path(source.path)
            for path in _walk(top):
                if path in seen:
                    continue
                if len(seen) >= MAX_FILES:
                    report.truncated = True
                    return
                seen.add(path)
                inside = "" if path == top else path.relative_to(top).as_posix()
                yield path, "/".join(part for part in (source.key, inside) if part)

    def _chunks(self, path: Path, key: str, text: str, extractor: DocumentTextExtractor | None) -> list[KnowledgeChunk]:
        """Passages with their start lines; extracted text has no source lines to point at, but may have pages."""
        suffix = path.suffix if extractor is None else extractor.text_suffix
        passages = chunk_document(suffix, text, self.chunk_size, self.chunk_overlap)
        starts: list[int] = []
        pages: list[int] = []
        if extractor is not None and extractor.paged:
            for number, line in enumerate(text.splitlines(), 1):
                match = _PAGE.fullmatch(line)
                if match:
                    starts.append(number)
                    pages.append(int(match[1]))
        return [
            KnowledgeChunk(
                key, index, passage.text, passage.line if extractor is None else None,
                page=pages[max(bisect_right(starts, passage.line) - 1, 0)] if pages else None,
            )
            for index, passage in enumerate(passages)
        ]


class _Writer:
    """Stores documents, embedding the passages of small ones together."""

    def __init__(self, base: KnowledgeBase) -> None:
        self._base = base
        self._waiting: list[tuple[StoredDocument, list[KnowledgeChunk]]] = []

    def add(self, document: StoredDocument, chunks: list[KnowledgeChunk]) -> None:
        self._waiting.append((document, chunks))
        if not self._base._embedding_live() or sum(len(waiting) for _document, waiting in self._waiting) >= EMBED_BATCH:
            self.flush()

    def flush(self) -> None:
        base, waiting, self._waiting = self._base, self._waiting, []
        vectors: list[Sequence[float]] | None = None
        if waiting and base._embedding_live():
            pieces = [chunk.content for _document, chunks in waiting for chunk in chunks]
            try:
                vectors = []
                for start in range(0, len(pieces), EMBED_BATCH):
                    vectors.extend(base.embedder.embed_texts(pieces[start:start + EMBED_BATCH]))  # type: ignore[union-attr]
                if len(vectors) != len(pieces):
                    raise ValueError(f"expected {len(pieces)} vectors, got {len(vectors)}")
            except Exception as exc:  # the text is still worth indexing for keywords
                base._pause_vectors(exc)
                vectors = None
        remaining = iter(vectors or ())
        for document, chunks in waiting:
            if vectors is not None:
                document = replace(document, model=base.embedding_model)
                chunks = [replace(chunk, embedding=tuple(next(remaining))) for chunk in chunks]
            base.store.put_document(document, chunks)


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


def _text(data: bytes) -> tuple[str, str]:
    """The file as text, and why there is none for binary content."""
    if b"\x00" in data[:8_192]:
        return "", "binary"
    try:
        return data.decode("utf-8"), ""
    except UnicodeDecodeError:
        return "", "binary"


def _extracted(extractor: DocumentTextExtractor, data: bytes) -> tuple[str, str]:
    try:
        text = extractor.extract(data)
    except ValueError as exc:
        logger.info("knowledge: could not extract text: %s", exc)
        return "", "unreadable"
    return text, "" if text.strip() else "no_text"


def _fuse(rankings: Sequence[tuple[str, Sequence[tuple[KnowledgeBase, KnowledgeChunk, float]]]]) -> list[_Candidate]:
    """Reciprocal rank fusion: each list adds 1 / (RRF_K + rank) to a chunk's score. One list alone stays as it is."""
    if len(rankings) == 1:
        method, ranking = rankings[0]
        return [_Candidate(base, chunk, score, (method,)) for base, chunk, score in ranking]
    fused: dict[tuple[int, str, int], _Candidate] = {}
    for method, ranking in rankings:
        for rank, (base, chunk, _score) in enumerate(ranking, 1):
            key = (id(base), chunk.path, chunk.index)
            before = fused.get(key) or _Candidate(base, chunk, 0.0, ())
            fused[key] = replace(before, score=before.score + 1 / (RRF_K + rank), methods=(*before.methods, method))
    return sorted(fused.values(), key=lambda found: found.score, reverse=True)


__all__ = [
    "KnowledgeBase", "RefreshReport", "checked_sources", "resolve_sources", "skipped_files", "was_truncated",
]
