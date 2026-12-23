"""The knowledge index in one SQLite file: FTS5 keyword search plus optional vectors.

FTS5 uses the trigram tokenizer, so text without spaces (Chinese, Japanese)
matches by substring as well as English does. A query is split into words;
words of three or more characters, and every three-character piece of a CJK
run, are OR'ed and ranked by BM25. A query whose words are all shorter falls
back to ``LIKE``.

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

SCHEMA_VERSION = "1"
_LIKE_LIMIT = 200
_CJK = r"぀-ヿ㐀-䶿一-鿿가-힯豈-﫿"
_RUNS = re.compile(f"[{_CJK}]+|[^\\W_{_CJK}]+")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS documents (
    path TEXT PRIMARY KEY, hash TEXT NOT NULL, size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY, path TEXT NOT NULL, idx INTEGER NOT NULL, line INTEGER,
    content TEXT NOT NULL, embedding BLOB
);
CREATE INDEX IF NOT EXISTS chunks_path ON chunks(path);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(content, tokenize='trigram');
"""


def query_terms(query: str) -> tuple[list[str], list[str]]:
    """Words FTS can match (three characters or more) and the shorter ones."""
    long: list[str] = []
    short: list[str] = []
    for run in _RUNS.findall(query.lower()):
        if len(run) < 3:
            short.append(run)
        elif re.match(f"[{_CJK}]", run):
            long.extend(run[index:index + 3] for index in range(len(run) - 2))
        else:
            long.append(run)
    return list(dict.fromkeys(long)), list(dict.fromkeys(short))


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
                path: StoredDocument(path, digest, size, mtime_ns, counts.get(path, 0))
                for path, digest, size, mtime_ns in db.execute(
                    "SELECT path, hash, size, mtime_ns FROM documents"
                )
            }

    def put_document(self, document: StoredDocument, chunks: Sequence[KnowledgeChunk]) -> None:
        with self._connect() as db:
            self._delete(db, [document.path])
            db.execute(
                "INSERT INTO documents (path, hash, size, mtime_ns) VALUES (?, ?, ?, ?)",
                (document.path, document.hash, document.size, document.mtime_ns),
            )
            for chunk in chunks:
                blob = array("f", chunk.embedding).tobytes() if chunk.embedding else None
                cursor = db.execute(
                    "INSERT INTO chunks (path, idx, line, content, embedding) VALUES (?, ?, ?, ?, ?)",
                    (document.path, chunk.index, chunk.line, chunk.content, blob),
                )
                db.execute(
                    "INSERT INTO chunks_fts (rowid, content) VALUES (?, ?)", (cursor.lastrowid, chunk.content),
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

    def keyword_search(self, query: str, limit: int) -> list[tuple[KnowledgeChunk, float]]:
        long, short = query_terms(query)
        with self._connect() as db:
            if long:
                expression = " OR ".join(f'"{term}"' for term in long)
                rows = db.execute(
                    "SELECT c.path, c.idx, c.line, c.content, bm25(chunks_fts) FROM chunks_fts "
                    "JOIN chunks c ON c.id = chunks_fts.rowid WHERE chunks_fts MATCH ? "
                    "ORDER BY bm25(chunks_fts) LIMIT ?",
                    (expression, limit),
                ).fetchall()
                return [(KnowledgeChunk(path, idx, content, line), -rank) for path, idx, line, content, rank in rows]
            if not short:
                return []
            clauses = " AND ".join("content LIKE ? ESCAPE '\\'" for _ in short)
            patterns = [f"%{_escape_like(term)}%" for term in short]
            rows = db.execute(
                f"SELECT path, idx, line, content FROM chunks WHERE {clauses} ORDER BY path, idx LIMIT ?",
                (*patterns, min(limit, _LIKE_LIMIT)),
            ).fetchall()
            return [(KnowledgeChunk(path, idx, content, line), 1.0) for path, idx, line, content in rows]

    def vector_search(self, vector: Sequence[float], limit: int) -> list[tuple[KnowledgeChunk, float]]:
        query = list(vector)
        query_norm = math.sqrt(sum(value * value for value in query))
        if not query_norm:
            return []
        scored: list[tuple[KnowledgeChunk, float]] = []
        with self._connect() as db:
            for path, idx, line, content, blob in db.execute(
                "SELECT path, idx, line, content, embedding FROM chunks WHERE embedding IS NOT NULL"
            ):
                stored = array("f")
                stored.frombytes(blob)
                if len(stored) != len(query):
                    continue
                norm = math.sqrt(sum(value * value for value in stored))
                if not norm:
                    continue
                score = sum(a * b for a, b in zip(query, stored, strict=True)) / (query_norm * norm)
                scored.append((KnowledgeChunk(path, idx, content, line), score))
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:limit]

    def chunk_counts(self) -> dict[str, int]:
        with self._connect() as db:
            return dict(db.execute("SELECT path, COUNT(*) FROM chunks GROUP BY path").fetchall())

    def get_meta(self, key: str) -> str:
        with self._connect() as db:
            row = db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            return str(row[0]) if row else ""

    def set_meta(self, key: str, value: str) -> None:
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


__all__ = ["SCHEMA_VERSION", "SqliteKnowledgeStore", "query_terms"]
