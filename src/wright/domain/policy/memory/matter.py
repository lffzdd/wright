"""Rules for matters: when one is out of sight, and when a new one is an old one again."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from ...model.memory import Matter
from .lifecycle import parse_time
from .write import decision_similarity

PUT_AWAY_DAYS = 60
# Titles are short, so two about the same thing share much of their words.
SAME_MATTER = 0.5

def should_put_away(matter: Matter, now: datetime) -> bool:
    moment = parse_time(matter.updated_at or matter.created_at)
    return matter.is_open and moment is not None and (now - moment).days >= PUT_AWAY_DAYS


def same_matter(title: str, matters: Sequence[Matter]) -> Matter | None:
    """The matter that ``title`` most likely names again."""
    scored = [(decision_similarity(title, item.title), item) for item in matters]
    score, found = max(scored, key=lambda pair: pair[0], default=(0.0, None))
    return found if score >= SAME_MATTER else None


__all__ = ["PUT_AWAY_DAYS", "same_matter", "should_put_away"]
