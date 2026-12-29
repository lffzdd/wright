"""Durable list-price accounting for model calls shared by Wright processes."""

from __future__ import annotations

import calendar
import math
import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

_RECENT_DAYS = 14
_EXTRA_COLUMNS: tuple[tuple[str, str], ...] = (
    ("input_tokens", "INTEGER NOT NULL DEFAULT 0"),
    ("output_tokens", "INTEGER NOT NULL DEFAULT 0"),
    ("session_id", "TEXT"),
    ("created_at", "REAL"),
    ("settled_at", "REAL"),
    # Rows written before these columns have no model and no cache counts.
    ("model", "TEXT"),
    ("provider", "TEXT"),
    # "plan" (a sign-in such as ChatGPT), "key" (an API key) or "free" (no credential).
    ("billing", "TEXT"),
    ("cache_read_tokens", "INTEGER NOT NULL DEFAULT 0"),
    ("cache_write_tokens", "INTEGER NOT NULL DEFAULT 0"),
    ("reasoning_tokens", "INTEGER NOT NULL DEFAULT 0"),
    # The work the request was made for; none for what no conversation asked for, such as a draft of a work.
    ("work", "TEXT"),
)


class BudgetExceeded(RuntimeError):
    """The request cannot be sent within the configured model budget."""


class UsageLedger:
    def __init__(self, path: Path, *, clock: Callable[[], datetime] | None = None):
        self.path = path
        self._clock = clock

    def _now(self) -> datetime:
        return self._clock() if self._clock is not None else datetime.now().astimezone()

    def _open(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=15)
        db.execute("""CREATE TABLE IF NOT EXISTS requests (
            id TEXT PRIMARY KEY, day TEXT NOT NULL, reserved INTEGER NOT NULL,
            cost INTEGER, tokens INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL,
            input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0,
            session_id TEXT, created_at REAL, settled_at REAL
        )""")
        existing = {row[1] for row in db.execute("PRAGMA table_info(requests)")}
        migrated = False
        for column, ddl in _EXTRA_COLUMNS:
            if column not in existing:
                try:
                    db.execute(f"ALTER TABLE requests ADD COLUMN {column} {ddl}")
                except sqlite3.OperationalError as exc:
                    # Another process opening the ledger at the same time added it first.
                    if "duplicate column" not in str(exc):
                        raise
                migrated = True
        if migrated:
            db.commit()
        return db

    def begin(
        self, limit_usd: int, bound: float | None, *, session_id: str | None = None,
        model: str | None = None, provider: str | None = None, billing: str | None = None,
        work: str | None = None,
    ) -> str:
        now = self._now()
        day = now.date().isoformat()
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
            db.execute(
                """INSERT INTO requests (
                    id, day, reserved, cost, tokens, state,
                    input_tokens, output_tokens, session_id, created_at, settled_at, model, provider, billing, work
                ) VALUES (?, ?, ?, NULL, 0, 'pending', 0, 0, ?, ?, NULL, ?, ?, ?, ?)""",
                (identity, day, reserved, session_id or None, now.timestamp(),
                 model or None, provider or None, billing or None, work or None),
            )
        return identity

    def settle(
        self,
        identity: str,
        cost: float | None,
        tokens: int,
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cache_read_tokens: int = 0,
        cache_write_tokens: int = 0,
        reasoning_tokens: int = 0,
    ) -> None:
        known = cost is not None and math.isfinite(cost) and cost >= 0
        settled_at = self._now().timestamp()
        with closing(self._open()) as db, db:
            db.execute(
                """UPDATE requests
                   SET cost = ?, tokens = ?, input_tokens = ?, output_tokens = ?, state = ?, settled_at = ?,
                       cache_read_tokens = ?, cache_write_tokens = ?, reasoning_tokens = ?
                   WHERE id = ? AND state = 'pending'""",
                (
                    math.ceil(cost * 1_000_000) if known else None,
                    tokens,
                    max(0, int(input_tokens)),
                    max(0, int(output_tokens)),
                    "priced" if known else "unknown",
                    settled_at,
                    max(0, int(cache_read_tokens)),
                    max(0, int(cache_write_tokens)),
                    max(0, int(reasoning_tokens)),
                    identity,
                ),
            )

    def month_by_work(self) -> dict[str, int]:
        """This month's tokens per work, as ``month`` counts them."""
        with closing(self._open()) as db:
            return dict(db.execute(
                """SELECT work, SUM(tokens) FROM requests
                    WHERE day LIKE ? AND work IS NOT NULL AND state != 'pending' GROUP BY work""",
                (self._now().date().isoformat()[:7] + "%",),
            ))

    def month(self) -> dict:
        today = self._now().date()
        month = today.isoformat()[:7]
        prev_month, prev_start, prev_end = _previous_month_window(today)
        recent_start = (today - timedelta(days=_RECENT_DAYS - 1)).isoformat()
        recent_end = today.isoformat()
        with closing(self._open()) as db:
            rows = db.execute(
                """SELECT day, SUM(COALESCE(cost, 0)), SUM(tokens), SUM(input_tokens), SUM(output_tokens),
                          COUNT(*), SUM(state = 'unknown'),
                          SUM(CASE WHEN state = 'pending' THEN reserved ELSE 0 END), SUM(state = 'pending')
                    FROM requests WHERE day LIKE ? GROUP BY day ORDER BY day""",
                (month + "%",),
            ).fetchall()
            recent_rows = db.execute(
                """SELECT day, SUM(COALESCE(cost, 0)), SUM(tokens), COUNT(*)
                    FROM requests WHERE day >= ? AND day <= ? GROUP BY day""",
                (recent_start, recent_end),
            ).fetchall()
            session_rows = db.execute(
                """SELECT session_id, MIN(created_at), MAX(COALESCE(settled_at, created_at))
                    FROM requests WHERE day LIKE ? AND session_id IS NOT NULL AND session_id != ''
                    GROUP BY session_id""",
                (month + "%",),
            ).fetchall()
            model_rows = db.execute(
                """SELECT COALESCE(model, ''), COALESCE(provider, ''), COALESCE(billing, ''), COUNT(*),
                          SUM(input_tokens), SUM(output_tokens), SUM(cache_read_tokens), SUM(cache_write_tokens),
                          SUM(reasoning_tokens), SUM(COALESCE(cost, 0)), SUM(state = 'unknown')
                    FROM requests WHERE day LIKE ? AND state != 'pending'
                    GROUP BY 1, 2, 3 ORDER BY SUM(input_tokens) + SUM(output_tokens) DESC""",
                (month + "%",),
            ).fetchall()
            work_rows = db.execute(
                """SELECT COALESCE(work, ''), COUNT(*), SUM(tokens), SUM(input_tokens), SUM(cache_read_tokens),
                          SUM(output_tokens)
                    FROM requests WHERE day LIKE ? AND state != 'pending'
                    GROUP BY 1 ORDER BY SUM(tokens) DESC""",
                (month + "%",),
            ).fetchall()
            cache_totals = db.execute(
                """SELECT COALESCE(SUM(cache_read_tokens), 0), COALESCE(SUM(cache_write_tokens), 0),
                          COALESCE(SUM(reasoning_tokens), 0)
                    FROM requests WHERE day LIKE ?""",
                (month + "%",),
            ).fetchone()
            prev_cost, prev_count = db.execute(
                "SELECT COALESCE(SUM(COALESCE(cost, 0)), 0), COUNT(*) FROM requests WHERE day >= ? AND day <= ?",
                (prev_start, prev_end),
            ).fetchone()

        days = [
            {
                "day": day,
                "cost_usd": cost / 1_000_000,
                "tokens": tokens,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "requests": count,
                "unknown": unknown,
                "reserved_usd": reserved / 1_000_000,
                "pending": pending,
            }
            for day, cost, tokens, input_tokens, output_tokens, count, unknown, reserved, pending in rows
        ]
        recent_by_day = {day: (cost, tokens, count) for day, cost, tokens, count in recent_rows}
        recent_days = []
        for offset in range(_RECENT_DAYS - 1, -1, -1):
            day_iso = (today - timedelta(days=offset)).isoformat()
            cost, tokens, count = recent_by_day.get(day_iso, (0, 0, 0))
            recent_days.append({
                "day": day_iso,
                "cost_usd": cost / 1_000_000,
                "tokens": tokens,
                "requests": count,
            })

        total_cost_micros = sum(row[1] for row in rows)
        total_cost_usd = total_cost_micros / 1_000_000
        durations = [
            max(0.0, end - start) / 60.0
            for _, start, end in session_rows
            if start is not None and end is not None
        ]
        avg_session_minutes = round(sum(durations) / len(durations), 2) if durations else None

        prev_cost_usd = prev_cost / 1_000_000
        delta_pct = round(((total_cost_usd - prev_cost_usd) / prev_cost_usd) * 100.0, 1) if prev_cost > 0 else None

        total_days = calendar.monthrange(today.year, today.month)[1]
        elapsed_days = today.day
        projected_cost_usd = round((total_cost_usd / elapsed_days) * total_days, 4) if total_cost_micros > 0 else 0.0

        # One row per model, provider and billing kind; rows written before models were
        # recorded share an empty model.
        models = [
            {
                "model": model, "provider": provider, "billing": billing, "requests": count,
                "input_tokens": input_tokens or 0, "output_tokens": output_tokens or 0,
                "cache_read_tokens": cache_read or 0, "cache_write_tokens": cache_write or 0,
                "reasoning_tokens": reasoning or 0, "cost_usd": (cost or 0) / 1_000_000, "unknown": unknown or 0,
            }
            for (model, provider, billing, count, input_tokens, output_tokens, cache_read, cache_write,
                 reasoning, cost, unknown) in model_rows
        ]
        return {
            "month": month,
            "days": days,
            "models": models,
            # Requests of older versions, and those no work made, share an empty one.
            "works": [
                {
                    "work": work, "requests": count, "tokens": tokens or 0, "input_tokens": input_tokens or 0,
                    "cache_read_tokens": cache_read or 0, "output_tokens": output_tokens or 0,
                }
                for work, count, tokens, input_tokens, cache_read, output_tokens in work_rows
            ],
            "recent_days": recent_days,
            "totals": {
                "cost_usd": total_cost_usd,
                "tokens": sum(row[2] for row in rows),
                "input_tokens": sum(row[3] for row in rows),
                "output_tokens": sum(row[4] for row in rows),
                "cache_read_tokens": cache_totals[0],
                "cache_write_tokens": cache_totals[1],
                "reasoning_tokens": cache_totals[2],
                "requests": sum(row[5] for row in rows),
                "sessions": len(session_rows),
                "avg_session_minutes": avg_session_minutes,
                "unknown": sum(row[6] for row in rows),
                "reserved_usd": sum(row[7] for row in rows) / 1_000_000,
                "pending": sum(row[8] for row in rows),
            },
            "comparison": {
                "previous_month": prev_month,
                "previous_cost_usd": prev_cost_usd,
                "has_previous_data": bool(prev_count),
                "delta_pct": delta_pct,
            },
            "forecast": {
                "elapsed_days": elapsed_days,
                "total_days": total_days,
                "projected_cost_usd": projected_cost_usd,
            },
        }


def _previous_month_window(today: date) -> tuple[str, str, str]:
    """Same elapsed day range in the previous calendar month."""
    prev_year, prev_month = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
    cutoff = min(today.day, calendar.monthrange(prev_year, prev_month)[1])
    prefix = f"{prev_year:04d}-{prev_month:02d}"
    return prefix, f"{prefix}-01", f"{prefix}-{cutoff:02d}"
