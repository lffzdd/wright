"""When a matter is out of sight."""

from __future__ import annotations

from datetime import datetime

from ...model.memory import Matter
from .lifecycle import parse_time

PUT_AWAY_DAYS = 60


def should_put_away(matter: Matter, now: datetime) -> bool:
    moment = parse_time(matter.updated_at or matter.created_at)
    return matter.is_open and moment is not None and (now - moment).days >= PUT_AWAY_DAYS


__all__ = ["PUT_AWAY_DAYS", "should_put_away"]
