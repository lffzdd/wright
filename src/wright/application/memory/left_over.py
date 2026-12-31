"""Turns still to be read for memories, kept so that another session can finish them.

What the user only mentions is saved after the conversation. A session that is closed
or killed first would lose it, unless that same session is opened again. Each turn is
held by one session for a while: the one that holds it reads it, so none is read twice.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ...core.logger import get_logger
from ...domain.model.memory.queued_turn import QueuedTurn
from .extract import ExtractionTurn

logger = get_logger(__name__)

# Longer than the wait for a pause in the conversation. A session that is still at work past it may lose
# the turn to another one, which reads it just as well.
HOLD_SECONDS = 600
# One reading. A session that is closed in the middle leaves the rest of it to the next.
READING_SECONDS = 60
MAX_TRIES = 3
MAX_TAKEN = 10
KEEP_SECONDS = 7 * 24 * 3600


class LeftOverTurns:
    def __init__(self, service: Any) -> None:
        self._service = service

    def _now(self) -> float:
        return self._service.clock().timestamp()

    def add(self, turn: ExtractionTurn, snapshot: dict[str, Any]) -> bool:
        """Whether it is kept. Without it the turn is only read by its own session, as far as that gets."""
        body = {key: snapshot[key] for key in ("episode", "unsaved", "memory_activity", "handled_facts") if key in snapshot}
        now = self._now()
        try:
            self._service.store.queue_turn(QueuedTurn(
                turn.root_run_id, turn.space_id, turn.session_id, now + HOLD_SECONDS, 0, now, body,
            ))
        except Exception as exc:
            logger.info("memory_queue failure_type=%s", type(exc).__name__)
            return False
        return True

    def hold(self, root: str, session_id: str) -> bool:
        """Take it for one reading. False when another session has it, or it was read or forgotten."""
        now = self._now()
        return self._service.store.hold_queued_turn(root, session_id, now=now, until=now + READING_SECONDS)

    def take(self, spaces: Sequence[str], session_id: str) -> list[QueuedTurn]:
        """Turns in these spaces that no session holds any more."""
        now = self._now()
        store = self._service.store
        try:
            store.drop_stale_queued_turns(created_before=now - KEEP_SECONDS, tries=MAX_TRIES, free_at=now)
            found = store.list_queued_turns(spaces, free_at=now, limit=MAX_TAKEN)
            return [
                item for item in found
                if item.holder != session_id
                and store.hold_queued_turn(item.root_run_id, session_id, now=now, until=now + HOLD_SECONDS)
            ]
        except Exception as exc:
            logger.info("memory_take_over failure_type=%s", type(exc).__name__)
            return []

    def done(self, roots: Sequence[str]) -> None:
        try:
            self._service.store.drop_queued_turns(roots)
        except Exception as exc:
            logger.info("memory_queue failure_type=%s", type(exc).__name__)

    def give_back(self, roots: Sequence[str], session_id: str) -> None:
        """Not read after all: free for the next session at once."""
        now = self._now()
        try:
            for root in roots:
                self._service.store.hold_queued_turn(root, session_id, now=now, until=now, counts=False)
        except Exception as exc:
            logger.info("memory_queue failure_type=%s", type(exc).__name__)


__all__ = ["LeftOverTurns"]
