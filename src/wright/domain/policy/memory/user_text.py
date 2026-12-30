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
_DO_NOT_SAVE = re.compile(
    r"(?:不要|别|不用|不必)(?:帮我)?(?:记|保存)|"
    r"\b(?:do not|don['’]t|never) (?:remember|save|store)\b", re.IGNORECASE,
)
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


# Match only the complete request. A subject, qualifier or reference to
# previous work is enough to keep normal recall, even for very short text.
_ROUTINE_COMMAND = re.compile(
    r"(?:(?:好的?|可以|行|嗯|ok(?:ay)?)[，,。.!！ ]*)?"
    r"(?:请 ?)?(?:继续(?:吧|执行)?|下一步|进入下一步|(?:跑|运行|执行)(?:一下|下|一遍)?测试)"
    r"|(?:(?:ok(?:ay)?|yes|sure)[,.! ]+)?(?:please )?"
    r"(?:continue|go ahead|proceed|next step|run (?:the )?tests)"
)

def should_skip_turn_recall(text: str) -> bool:
    """Skip selection for acknowledgements and a few standalone commands."""
    if is_trivial_user_text(text):
        return True
    if "?" in text or "？" in text:
        return False
    command = " ".join(normalize_user_text(text).split())
    return command in {"好", "可以", "行", "yes", "sure"} or _ROUTINE_COMMAND.fullmatch(command) is not None


def user_statements(text: str) -> Iterator[str]:
    """Exclude quoted instructions, requests not to save and open questions."""
    unquoted = _QUOTED_TEXT.sub(" ", text)
    sentences = re.split(r"(?<=[。！？!?])|\n+|\.\s+", unquoted)
    retained = []
    for sentence in sentences:
        if refusal := _DO_NOT_SAVE.search(sentence):
            # A stand-alone refusal may refer to everything before it.
            # Only isolate a refusal attached to its own preceding clause.
            if not re.search(r"\S[，,；;]", sentence[:refusal.start()].strip()):
                return
            continue
        if sentence.strip() and not sentence.endswith(("?", "？")):
            retained.extend(re.split(r"[;；]", sentence))
    yield from retained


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


def is_substantive_user_text(text: str) -> bool:
    """True when the text is present and not a pure greeting."""
    return isinstance(text, str) and not is_trivial_user_text(text)


__all__ = [
    "is_blank_user_text",
    "is_substantive_user_text",
    "is_trivial_user_text",
    "normalize_user_text",
    "should_skip_turn_recall",
    "user_statements",
]
