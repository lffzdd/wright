"""Reply settings are scoped more narrowly than read access."""

from __future__ import annotations

import re

from ...model.memory import GLOBAL_SPACE_ID, Fact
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
