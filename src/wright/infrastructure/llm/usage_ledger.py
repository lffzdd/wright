"""Durable list-price accounting for model calls shared by Wright processes."""

from __future__ import annotations

import math
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from uuid import uuid4


class BudgetExceeded(RuntimeError):
    """The request cannot be sent within the configured model budget."""


class UsageLedger:
    def __init__(self, path: Path):
        self.path = path

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=15)
        db.execute("""CREATE TABLE IF NOT EXISTS requests (
            id TEXT PRIMARY KEY, day TEXT NOT NULL, reserved INTEGER NOT NULL,
            cost INTEGER, tokens INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL
        )""")
        return db

    def begin(self, limit_usd: int, bound: float | None) -> str:
        day = datetime.now().astimezone().date().isoformat()
        identity = uuid4().hex
        if limit_usd and bound is None:
            raise BudgetExceeded("Model request paused: its maximum cost cannot be determined")
        reserved = math.ceil(bound * 1_000_000) if bound is not None else 0
        with closing(self._open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            consumed, unpriced = db.execute(
                """SELECT COALESCE(SUM(COALESCE(cost, reserved)), 0),
                   COALESCE(SUM(state = 'unknown' OR (state = 'pending' AND reserved = 0)), 0)
                   FROM requests WHERE day LIKE ?""",
                (day[:7] + "%",),
            ).fetchone()
            if limit_usd and (unpriced or consumed + reserved > limit_usd * 1_000_000):
                reason = "the current month's cost is incomplete" if unpriced else "the monthly budget is exhausted"
                raise BudgetExceeded(f"Model request paused: {reason}")
            db.execute("INSERT INTO requests VALUES (?, ?, ?, NULL, 0, 'pending')", (identity, day, reserved))
        return identity

    def settle(self, identity: str, cost: float | None, tokens: int) -> None:
        known = cost is not None and math.isfinite(cost) and cost >= 0
        with closing(self._open()) as db, db:
            db.execute(
                "UPDATE requests SET cost = ?, tokens = ?, state = ? WHERE id = ? AND state = 'pending'",
                (math.ceil(cost * 1_000_000) if known else None, tokens, "priced" if known else "unknown", identity),
            )

    def month(self) -> dict:
        month = datetime.now().astimezone().date().isoformat()[:7]
        with closing(self._open()) as db:
            rows = db.execute(
                """SELECT day, SUM(COALESCE(cost, 0)), SUM(tokens), COUNT(*), SUM(state = 'unknown'),
                          SUM(CASE WHEN state = 'pending' THEN reserved ELSE 0 END), SUM(state = 'pending')
                    FROM requests WHERE day LIKE ? GROUP BY day ORDER BY day""",
                (month + "%",),
            ).fetchall()
        return {
            "month": month,
            "days": [
                {"day": day, "cost_usd": cost / 1_000_000, "tokens": tokens, "requests": count, "unknown": unknown,
                 "reserved_usd": reserved / 1_000_000, "pending": pending}
                for day, cost, tokens, count, unknown, reserved, pending in rows
            ],
        }
