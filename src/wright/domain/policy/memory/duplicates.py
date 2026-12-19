"""Conservative fact identity shared by writes and periodic consolidation."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

from ...model.memory import USER_ORIGINS, Fact

# Only a complete, unqualified statement can name a reply default. Modifiers
# such as "only for reviews", negations and language variants must survive.
_ZH_LANGUAGE = r"(中文|英文|英语|简体中文|繁体中文)"
_REPLY_DEFAULTS = (
    re.compile(rf"(?:(?:用户|我)的?)?默认(?:交流|回复|回答)语言是{_ZH_LANGUAGE}"),
    re.compile(rf"(?:用户|我)?(?:希望|请)?默认(?:希望)?用{_ZH_LANGUAGE}(?:交流|回复|回答)"),
    re.compile(r"i prefer replies in (chinese|english)", re.IGNORECASE),
    re.compile(r"reply in (chinese|english) by default", re.IGNORECASE),
)
_LANGUAGES = {"中文": "chinese", "英文": "english", "英语": "english"}
_ZH_LIKES = re.compile(r"(?:用户|我)(?:喜欢|偏好)(.+)")
_PLAIN_PROSE = re.compile(r"[a-zA-Z ]+")
_TIER_ORDER = {"pinned": 0, "indexed": 1, "archived": 2}


def _body(fact: Fact) -> tuple[str, str]:
    text = unicodedata.normalize("NFC", fact.content).strip()
    if fact.sensitivity == "sensitive":
        return "literal", text
    if fact.is_user_preference:
        statement = re.sub(r"^(?:记住[，,]|别忘了)\s*", "", text).removesuffix("。").removesuffix(".")
        for pattern in _REPLY_DEFAULTS:
            if match := pattern.fullmatch(statement):
                language = match[1].lower()
                return "reply_language", _LANGUAGES.get(language, language)
        if match := _ZH_LIKES.fullmatch(statement):
            return "likes", match[1]

    # Keep signs, paths, decimals, case-sensitive flags and word boundaries.
    # In prose allow the optional commas around "not ..." and a final stop.
    prose = re.sub(r", (not [a-zA-Z ]+), ", r" \1 ", text.removesuffix("."))
    if _PLAIN_PROSE.fullmatch(prose):
        return "prose", prose.lower()
    return "literal", text.removesuffix("。")


def _context(fact: Fact) -> tuple[object, ...]:
    return (fact.space_id, fact.kind, fact.subject, fact.sensitivity, fact.why)


def find_duplicate(proposal: Fact, candidates: Iterable[Fact], *, from_agent: bool) -> Fact | None:
    context = _context(proposal)
    body = _body(proposal)
    for item in candidates:
        # An old inference cannot stand in for a user's direct statement.
        if item.origin == "agent_inferred" and proposal.origin in USER_ORIGINS:
            continue
        if _context(item) != context or (item.content != proposal.content and _body(item) != body):
            continue
        if item.markers == proposal.markers:
            return item
        # The model sometimes tags words like "中文" as if they were names.
        # Only the closed reply-language grammar rules out a private name.
        # Retain the original record, including all its protection markers.
        if from_agent and body[0] == "reply_language" and all(
            marker in item.markers or marker in proposal.content for marker in proposal.markers
        ):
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
