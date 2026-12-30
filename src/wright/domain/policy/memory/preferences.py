"""Reply settings are scoped more narrowly than read access."""

from __future__ import annotations

from ...model.memory import GLOBAL_SPACE_ID, Fact


def is_global_reply_default(fact: Fact) -> bool:
    return fact.space_id == GLOBAL_SPACE_ID and fact.is_user_preference and fact.tier != "archived"


def archived_override(fact: Fact) -> bool:
    return fact.is_user_preference and bool(fact.overrides) and fact.tier == "archived"


def preference_in_scope(fact: Fact, current_space: str) -> bool:
    """Only applicable preferences participate in automatic recall and overrides."""
    if not fact.is_user_preference:
        return True
    return not archived_override(fact) and fact.space_id in (GLOBAL_SPACE_ID, current_space)


def can_replace_preference(prior: Fact, proposal: Fact) -> bool:
    """A user's preference is replaced only by another user preference."""
    return not prior.is_user_preference or proposal.is_user_preference
