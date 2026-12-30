"""Shared normalization for real user text.

Admission, extraction and recall share normalization so a greeting is
recognized the same way. The function does not decide whether a turn is worth
storing; callers apply their own gates.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

# A signal in a quote or an open question is not a request to keep it.
_QUOTED_TEXT = re.compile(r'「[^」]*」|『[^』]*』|“[^”]*”|‘[^’]*’|"[^"]*"|`[^`]*`')
_TRIVIAL_USER_TEXTS = frozenset({
    "hi",
    "hello",
    "hey",
    "ok",
    "okay",
    "thanks",
    "thank you",
    "thx",
    "ty",
    "你好",
    "您好",
    "嗨",
    "在吗",
    "谢谢",
    "多谢",
    "好的",
    "嗯",
    "哦",
})
_EDGE_PUNCTUATION = " \t\r\n!！.。,，?？~～"


def user_statements(text: str) -> Iterator[str]:
    """Exclude quoted instructions and open questions."""
    unquoted = _QUOTED_TEXT.sub(" ", text)
    sentences = re.split(r"(?<=[。！？!?])|\n+|\.\s+", unquoted)
    for sentence in sentences:
        if sentence.strip() and not sentence.endswith(("?", "？")):
            yield from re.split(r"[;；]", sentence)


def normalize_user_text(text: str) -> str:
    """Fold case and strip surrounding whitespace and light punctuation."""
    return text.casefold().strip().strip(_EDGE_PUNCTUATION).strip()


def is_blank_user_text(text: str) -> bool:
    """True when the text has no characters left after normalization."""
    return not isinstance(text, str) or not normalize_user_text(text)


def is_trivial_user_text(text: str) -> bool:
    """True for blank text and the shared greeting/acknowledgement list."""
    if not isinstance(text, str):
        return True
    normalized = normalize_user_text(text)
    return not normalized or normalized in _TRIVIAL_USER_TEXTS


__all__ = [
    "is_blank_user_text",
    "is_trivial_user_text",
    "normalize_user_text",
    "user_statements",
]
