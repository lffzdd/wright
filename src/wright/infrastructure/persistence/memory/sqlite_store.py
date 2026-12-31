"""SQLite implementation of the memory store.

Each record is stored as its JSON form plus a few indexed columns used for
filtering. Ranking happens in Python (``domain.policy.memory.lexical``) because
SQLite's FTS tokenizers handle Chinese poorly and the record counts are small.

One connection is shared behind a re-entrant lock. WAL mode and a busy timeout
let several Wright processes use the same file.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from array import array
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from ....core.sqlite_wal import use_wal
from ....domain.gateway.memory import IMemoryStore
from ....domain.model.memory import (
    ChangeRecord,
    EpisodeRecord,
    Fact,
    Matter,
    MemoryConflictError,
    MemoryStoreError,
    Space,
)
from ....domain.model.memory.queued_turn import QueuedTurn

DATABASE_NAME = "memory.db"
SCHEMA_VERSION = "1"
MAX_EPISODES_PER_PROJECT = 500

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS spaces (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    binding TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS facts (
    id TEXT PRIMARY KEY,
    space_id TEXT NOT NULL,
    status TEXT NOT NULL,
    tier TEXT NOT NULL,
    revision INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    body TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS facts_by_space ON facts(space_id, status);
CREATE TABLE IF NOT EXISTS matters (
    id TEXT PRIMARY KEY,
    space_id TEXT NOT NULL,
    status TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    body TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS matters_by_space ON matters(space_id, status);
-- project_id says whose it is: a project's id, or the whole space id of a personal topic.
CREATE TABLE IF NOT EXISTS episodes (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    body TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS episodes_by_project ON episodes(project_id, created_at);
CREATE TABLE IF NOT EXISTS changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target_id TEXT NOT NULL,
    before TEXT,
    after TEXT,
    note TEXT NOT NULL DEFAULT '',
    reverted INTEGER NOT NULL DEFAULT 0,
    scope TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS changes_by_target ON changes(target_id);
CREATE TABLE IF NOT EXISTS queued_turns (
    root_run_id TEXT PRIMARY KEY,
    space_id TEXT NOT NULL,
    holder TEXT NOT NULL,
    held_until REAL NOT NULL,
    tries INTEGER NOT NULL,
    created_at REAL NOT NULL,
    body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS vectors (
    item_id TEXT PRIMARY KEY,
    model TEXT NOT NULL,
    digest TEXT NOT NULL,
    vector BLOB NOT NULL
);
-- A vector tells much of what its text said, so it goes in the same transaction, whoever deletes the text
-- or takes a part out of it.
CREATE TRIGGER IF NOT EXISTS facts_drop_vector AFTER DELETE ON facts BEGIN
    DELETE FROM vectors WHERE item_id = OLD.id;
END;
CREATE TRIGGER IF NOT EXISTS episodes_drop_vector AFTER DELETE ON episodes BEGIN
    DELETE FROM vectors WHERE item_id = OLD.id;
END;
CREATE TRIGGER IF NOT EXISTS episodes_change_vector AFTER UPDATE OF body ON episodes WHEN OLD.body IS NOT NEW.body BEGIN
    DELETE FROM vectors WHERE item_id = OLD.id;
END;
"""

# Change rows written before the scope column existed take it from their own
# snapshot (space_id, or repo:<project_id> for episodes). A row with no snapshot
# borrows it from another row about the same target.
_BACKFILL_CHANGE_SCOPE = """
UPDATE changes SET scope = COALESCE(
    json_extract(after, '$.space_id'),
    json_extract(before, '$.space_id'),
    'repo:' || json_extract(after, '$.project_id'),
    'repo:' || json_extract(before, '$.project_id'),
    ''
) WHERE scope = '';
UPDATE changes SET scope = COALESCE((
    SELECT other.scope FROM changes AS other
    WHERE other.target_id = changes.target_id AND other.scope != '' LIMIT 1
), '') WHERE scope = '';
CREATE INDEX IF NOT EXISTS changes_by_scope ON changes(scope, id);
"""


class SqliteMemoryStore(IMemoryStore):
    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory).expanduser().resolve()
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.directory / DATABASE_NAME
        self._lock = threading.RLock()
        self._depth = 0
        try:
            self._conn = sqlite3.connect(
                str(self.path), timeout=10, check_same_thread=False, isolation_level=None
            )
            self._conn.row_factory = sqlite3.Row
            use_wal(self._conn)
            self._conn.execute("PRAGMA busy_timeout=10000")
            self._conn.execute("PRAGMA foreign_keys=ON")
            # A deleted row is zeroed, not left in a free page for anyone with the file.
            self._conn.execute("PRAGMA secure_delete=ON")
            # executescript commits on its own, so it runs outside transaction().
            # Every statement in the schema is idempotent.
            self._conn.executescript(_SCHEMA)
            self._migrate_change_scope()
            self._conn.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)",
                (SCHEMA_VERSION,),
            )
        except sqlite3.Error as exc:
            raise MemoryStoreError(f"memory database unavailable: {exc}") from exc
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def _migrate_change_scope(self) -> None:
        columns = {row["name"] for row in self._conn.execute("PRAGMA table_info(changes)").fetchall()}
        if "scope" not in columns:
            self._conn.execute("ALTER TABLE changes ADD COLUMN scope TEXT NOT NULL DEFAULT ''")
            self._conn.executescript(_BACKFILL_CHANGE_SCOPE)
        else:
            self._conn.execute("CREATE INDEX IF NOT EXISTS changes_by_scope ON changes(scope, id)")

    def erase_residue(self) -> bool:
        """Old page images stay in the write-ahead log until a checkpoint empties it."""
        with self._lock:
            if self._conn.in_transaction:
                return False
            # Never wait on a reader here; the caller retries after a later write.
            self._conn.execute("PRAGMA busy_timeout=0")
            try:
                busy, _, _ = self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            except sqlite3.OperationalError:
                busy = 1
            finally:
                self._conn.execute("PRAGMA busy_timeout=10000")
            return not busy

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self._lock:
            outer = self._depth == 0
            if outer:
                self._conn.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield
            except BaseException:
                self._depth -= 1
                if outer:
                    self._conn.execute("ROLLBACK")
                raise
            self._depth -= 1
            if outer:
                self._conn.execute("COMMIT")

    def _execute(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            try:
                return self._conn.execute(sql, tuple(params))
            except sqlite3.Error as exc:
                raise MemoryStoreError(f"memory database error: {exc}") from exc

    # spaces ------------------------------------------------------------

    def upsert_space(self, space: Space) -> Space:
        with self.transaction():
            existing = self.get_space(space.id)
            if existing is not None:
                if space.binding and space.binding != existing.binding:
                    self._execute("UPDATE spaces SET binding = ? WHERE id = ?", (space.binding, space.id))
                    return Space(existing.id, existing.type, existing.name, existing.created_at, space.binding)
                return existing
            self._execute(
                "INSERT INTO spaces(id, type, name, created_at, binding) VALUES (?, ?, ?, ?, ?)",
                (space.id, space.type, space.name, space.created_at, space.binding),
            )
        return space

    def get_space(self, space_id: str) -> Space | None:
        row = self._execute("SELECT * FROM spaces WHERE id = ?", (space_id,)).fetchone()
        return _space(row) if row is not None else None

    def list_spaces(self) -> list[Space]:
        rows = self._execute("SELECT * FROM spaces ORDER BY created_at").fetchall()
        return [_space(row) for row in rows]

    # facts -------------------------------------------------------------

    def insert_fact(self, fact: Fact) -> Fact:
        with self.transaction():
            if self.get_fact(fact.id) is not None:
                raise MemoryStoreError(f"fact already exists: {fact.id}")
            self._execute(
                "INSERT INTO facts(id, space_id, status, tier, revision, updated_at, body) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (fact.id, fact.space_id, fact.status, fact.tier, fact.revision, fact.updated_at, _dump(fact.to_dict())),
            )
        return fact

    def replace_fact(self, fact: Fact, *, expected_revision: int | None = None) -> Fact:
        with self.transaction():
            current = self.get_fact(fact.id)
            if current is None:
                raise MemoryStoreError(f"fact not found: {fact.id}")
            if expected_revision is not None and current.revision != expected_revision:
                raise MemoryConflictError(
                    f"fact {fact.id} is at revision {current.revision}, not {expected_revision}"
                )
            self._execute(
                "UPDATE facts SET space_id = ?, status = ?, tier = ?, revision = ?, updated_at = ?, body = ? "
                "WHERE id = ?",
                (fact.space_id, fact.status, fact.tier, fact.revision, fact.updated_at, _dump(fact.to_dict()), fact.id),
            )
        return fact

    def get_fact(self, fact_id: str) -> Fact | None:
        row = self._execute("SELECT body FROM facts WHERE id = ?", (fact_id,)).fetchone()
        return Fact.from_dict(json.loads(row["body"])) if row is not None else None

    def list_facts(
        self,
        *,
        space_ids: Sequence[str] | None = None,
        statuses: Sequence[str] | None = ("active",),
        tiers: Sequence[str] | None = None,
        limit: int | None = None,
    ) -> list[Fact]:
        clauses, params = _filters((("space_id", space_ids), ("status", statuses), ("tier", tiers)))
        if clauses is None:
            return []
        sql = f"SELECT body FROM facts{clauses} ORDER BY updated_at DESC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(int(limit))
        facts: list[Fact] = []
        for row in self._execute(sql, params).fetchall():
            try:
                facts.append(Fact.from_dict(json.loads(row["body"])))
            except Exception:
                continue
        return facts

    def touch_facts(self, fact_ids: Sequence[str], at: str) -> None:
        if not fact_ids:
            return
        with self.transaction():
            for fact_id in dict.fromkeys(fact_ids):
                fact = self.get_fact(fact_id)
                if fact is None:
                    continue
                touched = fact.evolve(last_used_at=at, use_count=fact.use_count + 1)
                self._execute("UPDATE facts SET body = ? WHERE id = ?", (_dump(touched.to_dict()), fact_id))

    def purge_fact(self, fact_id: str) -> None:
        self._execute("DELETE FROM facts WHERE id = ?", (fact_id,))

    # matters -----------------------------------------------------------

    def insert_matter(self, matter: Matter) -> Matter:
        self._execute(
            "INSERT INTO matters(id, space_id, status, updated_at, body) VALUES (?, ?, ?, ?, ?)",
            (matter.id, matter.space_id, matter.status, matter.updated_at, _dump(matter.to_dict())),
        )
        return matter

    def replace_matter(self, matter: Matter, *, expected_revision: int | None = None) -> Matter:
        with self.transaction():
            current = self.get_matter(matter.id)
            if current is None:
                raise MemoryStoreError(f"matter not found: {matter.id}")
            if expected_revision is not None and current.revision != expected_revision:
                raise MemoryConflictError(f"matter {matter.id} is at revision {current.revision}, not {expected_revision}")
            self._execute(
                "UPDATE matters SET space_id = ?, status = ?, updated_at = ?, body = ? WHERE id = ?",
                (matter.space_id, matter.status, matter.updated_at, _dump(matter.to_dict()), matter.id),
            )
        return matter

    def get_matter(self, matter_id: str) -> Matter | None:
        row = self._execute("SELECT body FROM matters WHERE id = ?", (matter_id,)).fetchone()
        return Matter.from_dict(json.loads(row["body"])) if row is not None else None

    def list_matters(
        self, *, space_ids: Sequence[str] | None = None, statuses: Sequence[str] | None = ("open",),
    ) -> list[Matter]:
        clauses, params = _filters((("space_id", space_ids), ("status", statuses)))
        if clauses is None:
            return []
        matters: list[Matter] = []
        for row in self._execute(f"SELECT body FROM matters{clauses} ORDER BY updated_at DESC, id", params).fetchall():
            try:
                matters.append(Matter.from_dict(json.loads(row["body"])))
            except Exception:
                continue
        return matters

    def purge_matter(self, matter_id: str) -> None:
        self._execute("DELETE FROM matters WHERE id = ?", (matter_id,))

    # episodes ----------------------------------------------------------

    def save_episode(self, episode: EpisodeRecord) -> EpisodeRecord:
        with self.transaction():
            existing = self.get_episode(episode.id)
            if existing is not None:
                return existing
            self._execute(
                "INSERT INTO episodes(id, project_id, created_at, body) VALUES (?, ?, ?, ?)",
                (episode.id, _owner(episode.space_id), episode.created_at, _dump(episode.to_dict())),
            )
            self._execute(
                "DELETE FROM episodes WHERE project_id = ? AND id NOT IN ("
                "SELECT id FROM episodes WHERE project_id = ? ORDER BY created_at DESC, id DESC LIMIT ?)",
                (_owner(episode.space_id), _owner(episode.space_id), MAX_EPISODES_PER_PROJECT),
            )
        return episode

    def replace_episode(self, episode: EpisodeRecord) -> EpisodeRecord:
        self._execute(
            "UPDATE episodes SET project_id = ?, created_at = ?, body = ? WHERE id = ?",
            (_owner(episode.space_id), episode.created_at, _dump(episode.to_dict()), episode.id),
        )
        return episode

    def get_episode(self, episode_id: str) -> EpisodeRecord | None:
        row = self._execute("SELECT body FROM episodes WHERE id = ?", (episode_id,)).fetchone()
        if row is None:
            return None
        try:
            return EpisodeRecord.from_dict(json.loads(row["body"]))
        except Exception:
            return None

    def list_episodes(
        self, *, space_ids: Sequence[str] | None = None, limit: int | None = None
    ) -> list[EpisodeRecord]:
        sql = "SELECT body FROM episodes"
        params: list[Any] = []
        if space_ids is not None:
            ids = [_owner(item) for item in space_ids]
            if not ids:
                return []
            sql += f" WHERE project_id IN ({', '.join('?' for _ in ids)})"
            params.extend(ids)
        sql += " ORDER BY created_at DESC, id DESC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(int(limit))
        episodes: list[EpisodeRecord] = []
        for row in self._execute(sql, params).fetchall():
            try:
                episodes.append(EpisodeRecord.from_dict(json.loads(row["body"])))
            except Exception:
                continue
        return episodes

    def delete_episode(self, episode_id: str) -> bool:
        cursor = self._execute("DELETE FROM episodes WHERE id = ?", (episode_id,))
        return cursor.rowcount > 0

    # vectors -----------------------------------------------------------

    def list_vectors(self, model: str, item_ids: Sequence[str]) -> dict[str, tuple[str, Sequence[float]]]:
        found = {}
        rows = self._execute(
            "SELECT item_id, digest, vector FROM vectors WHERE model = ? AND item_id IN (SELECT value FROM json_each(?))",
            (model, json.dumps(list(item_ids))),
        ).fetchall()
        for row in rows:
            vector = array("f")
            vector.frombytes(row["vector"])
            found[row["item_id"]] = (row["digest"], vector)
        return found

    def save_vectors(self, model: str, vectors: Mapping[str, tuple[str, Sequence[float]]]) -> None:
        with self.transaction():
            for item_id, (digest, vector) in vectors.items():
                # The text may have been forgotten while its vector was being computed.
                self._execute(
                    "INSERT OR REPLACE INTO vectors(item_id, model, digest, vector) SELECT ?, ?, ?, ? "
                    "WHERE EXISTS (SELECT 1 FROM facts WHERE id = ?) OR EXISTS (SELECT 1 FROM episodes WHERE id = ?)",
                    (item_id, model, digest, array("f", vector).tobytes(), item_id, item_id),
                )

    # change log --------------------------------------------------------

    def append_change(
        self,
        *,
        at: str,
        actor: str,
        action: str,
        target_id: str,
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
        note: str = "",
        scope: str = "",
    ) -> ChangeRecord:
        cursor = self._execute(
            "INSERT INTO changes(at, actor, action, target_id, before, after, note, scope) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (at, actor, action, target_id, _dump_optional(before), _dump_optional(after), note, scope),
        )
        return ChangeRecord(
            int(cursor.lastrowid or 0), at, actor, action, target_id, before, after, note, scope=scope,  # type: ignore[arg-type]
        )

    def list_changes(
        self, *, limit: int = 100, target_id: str = "", scopes: Sequence[str] | None = None
    ) -> list[ChangeRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if target_id:
            clauses.append("target_id = ?")
            params.append(target_id)
        if scopes is not None:
            wanted = list(dict.fromkeys(scopes))
            if not wanted:
                return []
            clauses.append(f"scope IN ({', '.join('?' for _ in wanted)})")
            params.extend(wanted)
        sql = "SELECT * FROM changes"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        return [_change(row) for row in self._execute(sql, params).fetchall()]

    def scrub_changes(self, target_id: str) -> None:
        self._execute("UPDATE changes SET before = NULL, after = NULL, note = '' WHERE target_id = ?", (target_id,))

    def get_change(self, change_id: int) -> ChangeRecord | None:
        row = self._execute("SELECT * FROM changes WHERE id = ?", (change_id,)).fetchone()
        return _change(row) if row is not None else None

    def mark_reverted(self, change_id: int) -> None:
        self._execute("UPDATE changes SET reverted = 1 WHERE id = ?", (change_id,))

    # turns still to be read ---------------------------------------------

    def queue_turn(self, turn: QueuedTurn) -> None:
        self._execute(
            "INSERT OR REPLACE INTO queued_turns(root_run_id, space_id, holder, held_until, tries, created_at, body) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (turn.root_run_id, turn.space_id, turn.holder, turn.held_until, turn.tries, turn.created_at, _dump(turn.snapshot)),
        )

    def hold_queued_turn(self, root_run_id: str, holder: str, *, now: float, until: float, counts: bool = True) -> bool:
        return self._execute(
            "UPDATE queued_turns SET holder = ?, held_until = ?, tries = tries + ? "
            "WHERE root_run_id = ? AND (holder = ? OR held_until <= ?)",
            (holder, until, int(counts), root_run_id, holder, now),
        ).rowcount == 1

    def list_queued_turns(self, space_ids: Sequence[str], *, free_at: float, limit: int) -> list[QueuedTurn]:
        marks = ", ".join("?" for _ in space_ids)
        rows = self._execute(
            f"SELECT * FROM queued_turns WHERE held_until <= ? AND space_id IN ({marks}) ORDER BY created_at LIMIT ?",
            (free_at, *space_ids, limit),
        ).fetchall()
        return [
            QueuedTurn(row["root_run_id"], row["space_id"], row["holder"], row["held_until"], row["tries"],
                       row["created_at"], json.loads(row["body"]))
            for row in rows
        ]

    def drop_queued_turns(self, root_run_ids: Sequence[str]) -> None:
        with self.transaction():
            for root in root_run_ids:
                self._execute("DELETE FROM queued_turns WHERE root_run_id = ?", (root,))

    def drop_queued_turns_in(self, space_id: str | None) -> None:
        self._execute("DELETE FROM queued_turns WHERE ?1 IS NULL OR space_id = ?1", (space_id,))

    def drop_stale_queued_turns(self, *, created_before: float, tries: int, free_at: float) -> None:
        self._execute("DELETE FROM queued_turns WHERE created_at < ? OR (tries >= ? AND held_until <= ?)",
                      (created_before, tries, free_at))

    # meta --------------------------------------------------------------

    def get_meta(self, key: str) -> str | None:
        row = self._execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row is not None else None

    def set_meta(self, key: str, value: str) -> None:
        self._execute(
            "INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


def _owner(space_id: str) -> str:
    return space_id.removeprefix("repo:")


def _filters(columns: Sequence[tuple[str, Sequence[str] | None]]) -> tuple[str | None, list[Any]]:
    """A WHERE clause for the columns that are limited, or None when one of them allows nothing."""
    clauses: list[str] = []
    params: list[Any] = []
    for column, values in columns:
        if values is None:
            continue
        values = list(values)
        if not values:
            return None, []
        clauses.append(f"{column} IN ({', '.join('?' for _ in values)})")
        params.extend(values)
    return " WHERE " + " AND ".join(clauses) if clauses else "", params


def _dump(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _dump_optional(value: dict[str, Any] | None) -> str | None:
    return None if value is None else _dump(value)


def _space(row: sqlite3.Row) -> Space:
    return Space(row["id"], row["type"], row["name"], row["created_at"], row["binding"] or "")


def _change(row: sqlite3.Row) -> ChangeRecord:
    return ChangeRecord(
        id=int(row["id"]),
        at=row["at"],
        actor=row["actor"],
        action=row["action"],
        target_id=row["target_id"],
        before=json.loads(row["before"]) if row["before"] else None,
        after=json.loads(row["after"]) if row["after"] else None,
        note=row["note"] or "",
        reverted=bool(row["reverted"]),
        scope=row["scope"] or "",
    )


__all__ = ["DATABASE_NAME", "MAX_EPISODES_PER_PROJECT", "SqliteMemoryStore"]
