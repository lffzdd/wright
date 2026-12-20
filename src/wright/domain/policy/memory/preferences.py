"""Reply settings are scoped more narrowly than read access."""

from __future__ import annotations

import re
from collections.abc import Sequence

from ...model.memory import GLOBAL_SPACE_ID, Fact, personal_space_id
from .user_text import user_statements


def preference_in_scope(fact: Fact, current_space: str) -> bool:
    """Regular facts retain their normal read scope."""
    return not fact.is_user_preference or fact.space_id in (
        GLOBAL_SPACE_ID,
        current_space,
    )


# Only remove a direct instruction about this reply. A separate statement in
# the same message may still establish a durable preference.
_ONE_REPLY = re.compile(
    r"^(?:请)?(?:仅限?|只限?)?(?:这|本)(?:一)?(?:次|轮|回|条)(?:回复|回答)?"
    r"[，, ]*(?:请)?(?:先|只|暂时)?(?:用|以(?!后)|改用|换成|简短|详细|直接)[^。！？；\n]{0,36}?(?:回答|回复|作答)"
    r"|^(?:please )?(?:(?:for )?this (?:time|reply|answer|turn|response)(?: only)?|just this once)"
    r"[, ]+(?:please )?(?:reply|answer|respond)\b"
    r"|^(?:please )?(?:reply|answer|respond)\b[^.?!;\n]{0,48}\b(?:just this once|this time only|for this reply only)\b",
    re.IGNORECASE,
)


def preference_evidence(text: str) -> str:
    """Strip one-off reply instructions from potential long-term evidence."""
    # A comma can introduce a standing request in the same sentence.
    parts = re.split(
        r"(?<=[。！？；.!?;])\s*|\n+|[，,]\s*(?=以后|今后|记住|这次|这轮|from now on|remember\b|this time|for this reply)",
        text.strip(),
        flags=re.IGNORECASE,
    )
    retained = [part for part in parts if not _ONE_REPLY.match(part)]
    return text if len(retained) == len(parts) else " ".join(retained).strip()


def preference_sources(content: str, texts: tuple[str, ...]) -> tuple[str, ...]:
    """With a one-off exception, require the saved wording in the remaining text."""
    retained = tuple(part for text in texts if (part := preference_evidence(text)))
    if retained == texts:
        return texts
    # Overlap alone cannot distinguish "answer in English" from "answer in French".
    return retained if uses_user_wording(content, retained) else ()


def uses_user_wording(detail: str, texts: tuple[str, ...]) -> bool:
    """Accept a continuous span of a direct statement, without adding another scope."""
    proposal = " ".join(detail.split()).rstrip("。.!！")
    return bool(proposal) and any(
        proposal in " ".join(statement.split())
        for text in texts
        for statement in user_statements(text)
    )


# Only complete declarations qualify. Keep variants distinct and leave negation,
# task-specific conditions and additional preferences outside this grammar.
_ZH_LANGUAGE = r"(中文|英文|英语|简体中文|繁体中文|日语|法语)"
_EN_LANGUAGE = r"(chinese|english|japanese|french)"
_REPLY_DEFAULTS = (
    re.compile(rf"(?:(?:用户|我)的?)?默认(?:交流|回复|回答)语言是{_ZH_LANGUAGE}"),
    re.compile(rf"(?:用户|我)?(?:希望|请)?(?:以后|今后)?默认(?:希望|请)?(?:改)?用{_ZH_LANGUAGE}(?:交流|回复|回答)"),
    re.compile(rf"(?:以后|今后)(?:请)?(?:改)?用{_ZH_LANGUAGE}(?:交流|回复|回答)"),
    re.compile(rf"i prefer replies in {_EN_LANGUAGE}", re.IGNORECASE),
    re.compile(rf"(?:please )?(?:reply|answer|respond) in {_EN_LANGUAGE} by default", re.IGNORECASE),
)
_LANGUAGES = {"中文": "chinese", "英文": "english", "英语": "english", "日语": "japanese", "法语": "french"}


def reply_language_default(statement: str) -> str | None:
    """Shared by duplicate detection and same-space conflict checks."""
    text = statement.strip().removesuffix("。").removesuffix(".")
    for pattern in _REPLY_DEFAULTS:
        if match := pattern.fullmatch(text):
            language = match[1].lower()
            return _LANGUAGES.get(language, language)
    return None


# Scope is evidence for validating a proposed destination, never authorization
# to open a topic or select a different repository.
_SCOPE = re.compile(
    r"^(?:请)?(?:只|仅)?在(?:(?:这个|当前|本)(?:项目|仓库)"
    r"|(?P<topic>\w{1,60}?)(?:这个)?(?:个人)?话题)(?:里|中)?[，, ]*"
    r"|^(?:only )?in this (?:repo|repository|project)\b(?: only)?[, ]*"
    r"|^(?P<everywhere>全局|globally\b)[，, ]*",
    re.IGNORECASE,
)


def _matches_scope(match: re.Match[str], space_id: str) -> bool:
    if topic := match["topic"]:
        if topic in {"这个", "当前", "本"}:
            return space_id.startswith("personal:")
        return space_id == personal_space_id(topic)
    if match["everywhere"]:
        return space_id == GLOBAL_SPACE_ID
    return space_id.startswith("repo:")


_CONDITION = re.compile(
    r"^(?:(?:只|仅)在[^，。！？,]{1,48}时(?:候)?|(?:只|仅)当|only (?:when|if|while)\b)",
    re.IGNORECASE,
)


def _without_scope(text: str) -> str:
    return _SCOPE.sub("", text, count=1)


def preference_matches_statement(fact: Fact, texts: tuple[str, ...]) -> bool:
    """Check the user's statement even if a proposal drops a leading qualifier."""
    content, space_id = fact.content, fact.space_id
    scope = _SCOPE.match(content)
    if scope and not _matches_scope(scope, space_id):
        return False
    proposal = _without_scope(content)
    language = reply_language_default(proposal)
    statements = [part.strip() for text in texts for part in user_statements(text) if part.strip()]
    for statement in statements:
        if len(statements) > 1 and not uses_user_wording(content, (statement,)):
            continue
        if (scope := _SCOPE.match(statement)) and not _matches_scope(scope, space_id):
            return False
        original = _without_scope(statement)
        if _CONDITION.match(original) and not (_CONDITION.match(proposal) or _CONDITION.match(fact.why)):
            return False
        if language and (requested := reply_language_default(original)) and requested != language:
            return False
    return True


def _language_in_space(fact: Fact) -> str | None:
    if not fact.is_user_preference or fact.why or fact.sensitivity == "sensitive":
        return None
    scope = _SCOPE.match(fact.content)
    if scope and not _matches_scope(scope, fact.space_id):
        return None
    return reply_language_default(_without_scope(fact.content))


def can_replace_preference(prior: Fact, proposal: Fact) -> bool:
    if not prior.is_user_preference:
        return True
    if not proposal.is_user_preference:
        return False
    # A conditional exception leaves the general default in effect.
    return not (
        _language_in_space(prior)
        and (_CONDITION.match(_without_scope(proposal.content)) or _CONDITION.match(proposal.why))
    )


def conflicting_reply_defaults(proposal: Fact, candidates: Sequence[Fact]) -> list[Fact]:
    """Return possible replacement targets only for a changed, unqualified default."""
    language = _language_in_space(proposal)
    if not language:
        return []
    defaults = [
        (item, prior) for item in candidates
        if item.space_id == proposal.space_id and (prior := _language_in_space(item))
    ]
    if any(prior != language for _, prior in defaults):
        return [item for item, _ in defaults]
    return []
