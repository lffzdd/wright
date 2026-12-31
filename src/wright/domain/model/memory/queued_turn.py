"""A turn that is still to be read for memories."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class QueuedTurn:
    root_run_id: str
    space_id: str
    # The session that is to read it, until then (seconds since the epoch).
    holder: str
    held_until: float
    # How often a reading was begun.
    tries: int
    created_at: float
    # What a reading needs of the turn, as prepare_extraction takes it.
    snapshot: dict[str, Any]


__all__ = ["QueuedTurn"]
