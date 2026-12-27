"""How a configured model name maps onto the built-in model tables."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

# A dated snapshot ("gpt-5-2025-08-07", "claude-haiku-4-5-20251001") belongs to its family.
_SNAPSHOT_SUFFIX = re.compile(r"-(\d{8}|\d{4}-\d{2}-\d{2})$")


# GPT-5 and everything after it, and the o series.
_TAKES_EFFORT = re.compile(r"(gpt-([5-9]|[1-9]\d+)|o[1-9])(?![0-9a-z])")


# Every level some provider takes, from the least reasoning to the most.
EFFORT_LEVELS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")


def effort_levels_by_name(model: str) -> tuple[str, ...]:
    """The levels to offer when no list says: those every OpenAI reasoning model takes, else none."""
    if _TAKES_EFFORT.match(name_and_bare(normalize_model_name(model))[-1]) is None:
        return ()
    return ("low", "medium", "high")


def known_efforts(values: Iterable[object]) -> tuple[str, ...]:
    """The levels among ``values`` that Wright knows, in order."""
    given = {value for value in values if isinstance(value, str)}
    return tuple(level for level in EFFORT_LEVELS if level in given)


def nearest_effort(effort: str, levels: Sequence[str]) -> str:
    """The level a model works at when ``effort`` is asked for: itself, else the next lower one it has, else its lowest.

    "default" and a model without levels give "default". Reasoning is only switched off when that was asked for.
    """
    if effort not in EFFORT_LEVELS or not levels:
        return "default"
    if effort in levels:
        return effort
    reasoning = known_efforts(level for level in levels if level != "none")
    if not reasoning:
        return "default"
    wanted = EFFORT_LEVELS.index(effort)
    lower = [level for level in reasoning if EFFORT_LEVELS.index(level) < wanted]
    return lower[-1] if lower else reasoning[0]


def normalize_model_name(model: str | None) -> str:
    return (model or "").strip().lower()


def name_and_bare(key: str) -> tuple[str, ...]:
    """The name, then without a gateway's vendor prefix ("openai/gpt-5" -> "gpt-5")."""
    return tuple(dict.fromkeys((key, key.rsplit("/", 1)[-1])))


def snapshot_family(name: str) -> str:
    return _SNAPSHOT_SUFFIX.sub("", name)


__all__ = [
    "EFFORT_LEVELS", "effort_levels_by_name", "known_efforts", "name_and_bare", "nearest_effort",
    "normalize_model_name", "snapshot_family",
]
