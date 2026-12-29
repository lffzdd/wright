"""Reminders that older versions kept in the memory database, before they became schedules."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from ....core.json_file import replace_text
from .sqlite_store import DATABASE_NAME

BACKUP_NAME = "reminders-before-schedules.json"


@dataclass(frozen=True)
class OldCommitment:
    id: str
    space_id: str
    content: str
    due: str
    # When to tell the person; None when it had no time, or they were told already.
    due_at: float | None


def move_commitments(directory: Path, repo_space: str, move: Callable[[OldCommitment], bool]) -> int:
    """Hand every open one of this project, or of none, to ``move`` and close those it has kept elsewhere.

    They are written to a file before the first one. What ``move`` does not take stays open for the next time.
    """
    path = directory / DATABASE_NAME
    if not path.is_file():
        return 0
    connection = sqlite3.connect(path, timeout=10, isolation_level=None)
    try:
        if connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'commitments'").fetchone() is None:
            return 0
        found = _open_ones(connection, repo_space)
        if not found:
            return 0
        _back_up(found, directory / BACKUP_NAME)
        moved = 0
        for item in found:
            if move(item):
                connection.execute(
                    "UPDATE commitments SET status = 'dismissed', body = json_set(body, '$.status', 'dismissed') "
                    "WHERE id = ?", (item.id,),
                )
                moved += 1
        return moved
    finally:
        connection.close()


def _open_ones(connection: sqlite3.Connection, repo_space: str) -> list[OldCommitment]:
    rows = connection.execute(
        "SELECT c.id, c.space_id, c.due, c.body, "
        "EXISTS(SELECT 1 FROM commitment_reminders r WHERE r.commitment_id = c.id AND r.due = c.due "
        "AND r.lease_until IS NULL) FROM commitments c "
        "WHERE c.status = 'open' AND (c.space_id NOT LIKE 'repo:%' OR c.space_id = ?) ORDER BY c.due, c.id",
        (repo_space,),
    ).fetchall()
    return [
        OldCommitment(item_id, space_id, str(json.loads(body).get("content") or ""), due, None if told else _moment(due))
        for item_id, space_id, due, body, told in rows
    ]


def _moment(due: str) -> float | None:
    """Local time; a day alone meant its end."""
    if not due:
        return None
    try:
        return datetime.fromisoformat(due if "T" in due else f"{due}T23:59:59").timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def _back_up(found: Sequence[OldCommitment], target: Path) -> None:
    """Only the reminders: a copy of the database would keep what is forgotten later."""
    try:
        kept = {item["id"]: item for item in json.loads(target.read_text(encoding="utf-8"))}
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        kept = {}
    for item in found:
        kept.setdefault(item.id, asdict(item))
    replace_text(target, json.dumps(list(kept.values()), ensure_ascii=False, indent=2) + "\n", mode=0o600)


__all__ = ["BACKUP_NAME", "OldCommitment", "move_commitments"]
