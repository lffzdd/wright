"""The knowledge index in one SQLite file: FTS5 keyword search plus optional vectors.

The keyword index holds each passage as the words ``lexical.tokenize`` makes of
it: identifiers in parts, and text without spaces (Chinese, Japanese) as pairs
of characters. So a question finds a passage that shares some of its words.
A query's words are OR'ed and ranked by BM25; one that matches none of them
falls back to ``LIKE``, which finds a part of a word.

Vectors are stored as float32 blobs and compared in Python. That is fine for
the few thousand chunks a project's documents make; a larger index wants a
vector extension.

The file is a cache of the project's files: a schema change drops and
rebuilds it.
"""

from __future__ import annotations

import math
import re
import sqlite3
import threading
from array import array
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from ...core.sqlite_wal import use_wal
from ...domain.model.knowledge import KnowledgeChunk, StoredDocument
from ...domain.policy.memory.lexical import tokenize

SCHEMA_VERSION = "2"
_LIKE_LIMIT = 200
_MAX_TERMS = 64
_WORDS = re.compile(r"\w+")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS documents (
    path TEXT PRIMARY KEY, hash TEXT NOT NULL, size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL,
    model TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY, path TEXT NOT NULL, idx INTEGER NOT NULL, line INTEGER,
    page INTEGER, content TEXT NOT NULL, embedding BLOB
);
CREATE INDEX IF NOT EXISTS chunks_path ON chunks(path);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(words, tokenize='porter unicode61');
"""


def query_terms(query: str) -> list[str]:
    """The words to look for; single Chinese characters only when there is nothing longer."""
    terms = list(dict.fromkeys(tokenize(query)))
    longer = [term for term in terms if len(term) > 1 or term.isascii()]
    return (longer or terms)[:_MAX_TERMS]


class SqliteKnowledgeStore:
    """``KnowledgeStore`` backed by one SQLite file; safe to share between threads."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._ready = False

    @classmethod
    def exists(cls, path: Path | str) -> bool:
        return Path(path).is_file()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            if not self._ready:
                self._create()
            connection = sqlite3.connect(self.path, timeout=10)
            try:
                with connection:
                    yield connection
            finally:
                connection.close()

    def _create(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=10)
        try:
            use_wal(connection)
            version = None
            try:
                row = connection.execute("SELECT value FROM meta WHERE key = 'schema'").fetchone()
                version = row[0] if row else None
            except sqlite3.OperationalError:
                pass
            if version not in (None, SCHEMA_VERSION):
                for table in ("chunks_fts", "chunks", "documents", "meta"):
                    connection.execute(f"DROP TABLE IF EXISTS {table}")
            connection.executescript(_SCHEMA)
            connection.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('schema', ?)", (SCHEMA_VERSION,),
            )
            connection.commit()
        finally:
            connection.close()
        self._ready = True

    def documents(self) -> dict[str, StoredDocument]:
        with self._connect() as db:
            counts = dict(db.execute("SELECT path, COUNT(*) FROM chunks GROUP BY path").fetchall())
            return {
                path: StoredDocument(path, digest, size, mtime_ns, counts.get(path, 0), model)
                for path, digest, size, mtime_ns, model in db.execute(
                    "SELECT path, hash, size, mtime_ns, model FROM documents"
                )
            }

    def put_document(self, document: StoredDocument, chunks: Sequence[KnowledgeChunk]) -> None:
        with self._connect() as db:
            self._delete(db, [document.path])
            db.execute(
                "INSERT INTO documents (path, hash, size, mtime_ns, model) VALUES (?, ?, ?, ?, ?)",
                (document.path, document.hash, document.size, document.mtime_ns, document.model),
            )
            for chunk in chunks:
                blob = array("f", chunk.embedding).tobytes() if chunk.embedding else None
                cursor = db.execute(
                    "INSERT INTO chunks (path, idx, line, page, content, embedding) VALUES (?, ?, ?, ?, ?, ?)",
                    (document.path, chunk.index, chunk.line, chunk.page, chunk.content, blob),
                )
                db.execute(
                    "INSERT INTO chunks_fts (rowid, words) VALUES (?, ?)",
                    (cursor.lastrowid, " ".join(tokenize(chunk.content))),
                )

    def touch_document(self, document: StoredDocument) -> None:
        with self._connect() as db:
            db.execute(
                "UPDATE documents SET size = ?, mtime_ns = ? WHERE path = ?",
                (document.size, document.mtime_ns, document.path),
            )

    def remove_documents(self, paths: Iterable[str]) -> None:
        paths = list(paths)
        if not paths:
            return
        with self._connect() as db:
            self._delete(db, paths)

    @staticmethod
    def _delete(db: sqlite3.Connection, paths: list[str]) -> None:
        for path in paths:
            db.execute(
                "DELETE FROM chunks_fts WHERE rowid IN (SELECT id FROM chunks WHERE path = ?)", (path,),
            )
            db.execute("DELETE FROM chunks WHERE path = ?", (path,))
            db.execute("DELETE FROM documents WHERE path = ?", (path,))

    def keyword_search(
        self, query: str, limit: int, within: Sequence[str] | None = None,
    ) -> list[tuple[KnowledgeChunk, float]]:
        terms = query_terms(query)
        inside, keys = _inside(within)
        if not terms:
            return []
        with self._connect() as db:
            rows = db.execute(
                "SELECT c.path, c.idx, c.line, c.page, c.content, -bm25(chunks_fts) FROM chunks_fts "
                f"JOIN chunks c ON c.id = chunks_fts.rowid WHERE chunks_fts MATCH ? AND {inside} "
                "ORDER BY bm25(chunks_fts) LIMIT ?",
                (" OR ".join(f'"{term}"' for term in terms), *keys, limit),
            ).fetchall()
            if not rows:
                words = _WORDS.findall(query)
                clauses = " AND ".join("content LIKE ? ESCAPE '\\'" for _ in words)
                rows = db.execute(
                    f"SELECT path, idx, line, page, content, 1.0 FROM chunks WHERE {clauses} AND {inside} "
                    "ORDER BY path, idx LIMIT ?",
                    (*(f"%{_escape_like(word)}%" for word in words), *keys, min(limit, _LIKE_LIMIT)),
                ).fetchall()
            return [
                (KnowledgeChunk(path, idx, content, line, page=page), score)
                for path, idx, line, page, content, score in rows
            ]

    def vector_search(
        self, vector: Sequence[float], limit: int, within: Sequence[str] | None = None,
    ) -> list[tuple[KnowledgeChunk, float]]:
        query = list(vector)
        query_norm = math.sqrt(sum(value * value for value in query))
        if not query_norm:
            return []
        scored: list[tuple[KnowledgeChunk, float]] = []
        inside, keys = _inside(within)
        with self._connect() as db:
            for path, idx, line, page, content, blob in db.execute(
                f"SELECT path, idx, line, page, content, embedding FROM chunks WHERE embedding IS NOT NULL AND {inside}", keys,
            ):
                stored = array("f")
                stored.frombytes(blob)
                if len(stored) != len(query):
                    continue
                norm = math.sqrt(sum(value * value for value in stored))
                if not norm:
                    continue
                score = sum(a * b for a, b in zip(query, stored, strict=True)) / (query_norm * norm)
                scored.append((KnowledgeChunk(path, idx, content, line, page=page), score))
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:limit]

    def chunk_counts(self) -> dict[str, int]:
        with self._connect() as db:
            return dict(db.execute("SELECT path, COUNT(*) FROM chunks GROUP BY path").fetchall())

    def models(self) -> set[str]:
        with self._connect() as db:
            return {row[0] for row in db.execute("SELECT DISTINCT model FROM documents")}

    def get_meta(self, key: str) -> str:
        with self._connect() as db:
            row = db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            return str(row[0]) if row else ""

    def set_meta(self, key: str, value: str) -> None:
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))


def _inside(within: Sequence[str] | None) -> tuple[str, list[str | int]]:
    """A condition on ``path``, and what goes into it."""
    if within is None or "" in within:
        return "1", []
    values: list[str | int] = []
    for key in within:
        values += [key, len(key) + 1, f"{key}/"]
    return f"({' OR '.join('path = ? OR substr(path, 1, ?) = ?' for _ in within) or '0'})", values


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


__all__ = ["SCHEMA_VERSION", "SqliteKnowledgeStore", "query_terms"]
