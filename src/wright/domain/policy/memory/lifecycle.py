"""Lifecycle rules: what stays resident, what decays, what is dropped.

All thresholds are starting values, not tuned numbers.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from ...model.memory import EpisodeRecord, Fact

QUARANTINE_DAYS = 7
INFERRED_IDLE_DAYS = 60
INFERRED_DELETE_DAYS = 180
PROMOTE_SOURCES = 2
PROMOTE_USES = 3
EPISODE_COMPACT_DAYS = 30


def parse_time(value: str) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _age_days(value: str, now: datetime) -> float:
    moment = parse_time(value)
    if moment is None:
        return 0.0
    return max(0.0, (now - moment).total_seconds() / 86_400)


def last_touch(fact: Fact) -> str:
    return fact.last_used_at or fact.updated_at or fact.created_at


@dataclass(frozen=True)
class FactAction:
    action: str  # "delete" | "demote" | "promote"
    reason: str


def fact_lifecycle(fact: Fact, now: datetime) -> FactAction | None:
    if fact.status == "quarantined":
        if _age_days(fact.created_at, now) > QUARANTINE_DAYS:
            return FactAction("delete", "quarantine_expired")
        return None
    if fact.status != "active":
        return None
    idle = _age_days(last_touch(fact), now)
    inferred = fact.origin == "agent_inferred"
    # What the user said stays as they left it. Only what was inferred has to prove itself.
    if not inferred or fact.tier == "pinned":
        return None
    if fact.always_applies:
        return FactAction("demote", "idle") if idle > INFERRED_IDLE_DAYS else None
    if fact.kind == "rule":
        episode_sources = [item for item in fact.sources if item.startswith("ep-")]
        if len(set(episode_sources)) >= PROMOTE_SOURCES or fact.use_count >= PROMOTE_USES:
            return FactAction("promote", "repeated_evidence")
    return FactAction("delete", "inferred_unused") if idle > INFERRED_DELETE_DAYS else None


def episode_should_compact(episode: EpisodeRecord, now: datetime) -> bool:
    return not episode.compacted and _age_days(episode.created_at, now) > EPISODE_COMPACT_DAYS


__all__ = [
    "EPISODE_COMPACT_DAYS",
    "QUARANTINE_DAYS",
    "FactAction",
    "episode_should_compact",
    "fact_lifecycle",
    "last_touch",
    "parse_time",
]
