"""Reply settings are scoped more narrowly than read access."""

from __future__ import annotations

import re

from ...model.memory import GLOBAL_SPACE_ID, Fact, personal_space_id
from .user_text import is_trivial_user_text, normalize_user_text, user_statements


def is_global_reply_default(fact: Fact) -> bool:
    return fact.space_id == GLOBAL_SPACE_ID and fact.is_user_preference and fact.tier != "archived"


def archived_override(fact: Fact) -> bool:
    return fact.is_user_preference and bool(fact.overrides) and fact.tier == "archived"


def preference_in_scope(fact: Fact, current_space: str) -> bool:
    """Only applicable preferences participate in automatic recall and overrides."""
    if not fact.is_user_preference:
        return True
    return not archived_override(fact) and fact.space_id in (GLOBAL_SPACE_ID, current_space)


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
    retained = []
    for part in parts:
        if match := _ONE_REPLY.match(part):
            # Skip commas inside the instruction itself ("For this reply, ...").
            tail = re.split(r"[，,]", part[match.end():], maxsplit=1)
            if len(tail) > 1:
                retained.append(tail[1].strip())
        else:
            retained.append(part)
    return text if retained == parts else " ".join(retained).strip()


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


def complete_preference_group(parts: tuple[str, ...], texts: tuple[str, ...]) -> bool:
    """Check the agent's proposed boundaries. Never generate parts from punctuation."""
    if len(texts) != 1 or not 2 <= len(parts) <= 4:
        return False
    text = texts[0].strip()
    if preference_evidence(text) != text or not all(part.strip() for part in parts):
        return False
    if tuple(part.strip().rstrip(".") for part in user_statements(text)) != tuple(
        part.strip().rstrip(".") for part in parts
    ):
        return False
    # No omitted qualifiers, questions, quoted spans or semicolon fragments.
    for part in parts:
        part = part.strip()
        if not text.startswith(part) or _CONDITION.match(part) or _SCOPE.match(part):
            return False
        text = text[len(part):]
        if text and not part.endswith(("。", "！", "!", ".")) and not text.startswith("\n"):
            return False
        text = text.lstrip()
    return not text


def _without_scope(text: str) -> str:
    return _SCOPE.sub("", text, count=1)


def preference_matches_statement(fact: Fact, texts: tuple[str, ...]) -> bool:
    """Check the user's statement even if a proposal drops a leading qualifier."""
    content, space_id = fact.content, fact.space_id
    scope = _SCOPE.match(content)
    if scope and not _matches_scope(scope, space_id):
        return False
    proposal = _without_scope(content)
    statements = [part.strip() for text in texts for part in user_statements(text) if part.strip()]
    for statement in statements:
        if len(statements) > 1 and not uses_user_wording(content, (statement,)):
            continue
        if (scope := _SCOPE.match(statement)) and not _matches_scope(scope, space_id):
            return False
        original = _without_scope(statement)
        if _CONDITION.match(original) and not (_CONDITION.match(proposal) or _CONDITION.match(fact.why)):
            return False
    return True


def preference_suffix(prior: Fact, proposal: str) -> str:
    """Identify appends before a generic edit can drop words from the new statement."""
    original = prior.content.rstrip("。.!！")
    if not prior.is_user_preference or not original or not proposal.startswith(original):
        return ""
    suffix = proposal[len(original):]
    return suffix if suffix.strip(" 。.!！") else ""


def is_verbatim_clarification(prior: Fact, suffix: str, texts: tuple[str, ...]) -> bool:
    """The prior statement and the user's new sentence have separate sources.

    Keep the boundary between them. A word-level edit would treat the old
    sentence's final punctuation as part of the new claim.
    """
    if prior.tier == "archived" or len(texts) != 1:
        return False
    reply = texts[0].strip()
    if is_trivial_user_text(reply) or normalize_user_text(reply) in {"对", "是", "是的", "不是", "不", "yes", "no"}:
        return False
    if list(user_statements(reply)) != [reply] or preference_evidence(reply) != reply:
        return False
    if (scope := _SCOPE.match(reply)) and not _matches_scope(scope, prior.space_id):
        return False
    if _CONDITION.match(_without_scope(reply)):
        return False
    return (
        suffix.startswith(("。", ".", "!", "！", "；", ";"))
        and suffix[1:].strip().rstrip("。.!！") == " ".join(reply.split()).rstrip("。.!！")
    )


def can_replace_preference(prior: Fact, proposal: Fact) -> bool:
    """A user's preference is replaced only by another user preference."""
    return not prior.is_user_preference or proposal.is_user_preference
