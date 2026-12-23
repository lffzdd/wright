"""Switching a SQLite database to write-ahead logging while other processes open it."""

from __future__ import annotations

import sqlite3
import time


def use_wal(connection: sqlite3.Connection, *, timeout: float = 10.0) -> None:
    """Turn on WAL, waiting for others that create the same database now.

    SQLite answers "locked" to this statement at once, whatever busy timeout
    is set. Once one process has made the switch, it holds for everybody.
    """
    deadline = time.monotonic() + timeout
    while True:
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc) or time.monotonic() >= deadline:
                raise
            time.sleep(0.02)


__all__ = ["use_wal"]
