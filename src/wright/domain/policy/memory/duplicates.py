"""Conservative fact identity shared by writes and periodic consolidation."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

from ...model.memory import USER_ORIGINS, Fact

_PLAIN_PROSE = re.compile(r"[a-zA-Z ]+")
_TIER_ORDER = {"pinned": 0, "indexed": 1, "archived": 2}


def _body(fact: Fact) -> str:
    """The same text, not the same meaning: meaning is the model's call."""
    text = " ".join(unicodedata.normalize("NFKC", fact.content).split())
    if fact.sensitivity == "sensitive":
        return text
    text = text.rstrip("。.!！")
    # Keep signs, paths, decimals and case-sensitive flags; only plain prose
    # ignores case and commas.
    prose = re.sub(r"\s*,\s*", " ", text)
    return prose.lower() if _PLAIN_PROSE.fullmatch(prose) else text


def _context(fact: Fact) -> tuple[object, ...]:
    return (fact.space_id, fact.kind, fact.subject, fact.sensitivity, fact.why)


def find_duplicate(proposal: Fact, candidates: Iterable[Fact]) -> Fact | None:
    """The same text in the same space is one fact, whatever reason or kind the writer gave."""
    body = _body(proposal)
    for item in candidates:
        # An old inference cannot stand in for a user's direct statement.
        if item.origin == "agent_inferred" and proposal.origin in USER_ORIGINS:
            continue
        if item.space_id == proposal.space_id and item.sensitivity == proposal.sensitivity and _body(item) == body:
            return item
    return None


def duplicate_pairs(facts: Iterable[Fact]) -> Iterable[tuple[Fact, Fact]]:
    """Yield (keeper, redundant) without discarding provenance or sharing restrictions."""
    seen: dict[tuple[object, ...], Fact] = {}
    for fact in sorted(facts, key=lambda item: (_TIER_ORDER[item.tier], item.created_at)):
        if fact.extra:
            continue
        key = (_context(fact), _body(fact), fact.markers, fact.origin, fact.sources, fact.shareable)
        keeper = seen.setdefault(key, fact)
        if keeper is not fact:
            yield keeper, fact
