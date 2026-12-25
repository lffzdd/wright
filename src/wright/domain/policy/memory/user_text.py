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

# Require a complete directive, not "memory mapping" or "记忆化搜索".
_PAUSE_MEMORY = re.compile(
    r"(?:^|[，,。.!！;；\n])\s*(?:"
    r"(?:但(?:是)?)?(?:请)?(?:(?:这|本)(?:一)?(?:次|轮|回合|条消息|次回答)[，,]?\s*)?"
    r"(?:请)?(?:先|暂时|临时)?(?:(?:别|不要|不)(?:使用|用|读取|参考|调用|查阅)|暂停|停用|禁用|关闭)"
    r"(?:我的|之前的|已有的|已保存的|任何)?(?:长期)?记忆(?:功能)?"
    r"|(?:but\s+)?(?:please\s+)?(?:for this (?:turn|reply|answer),?\s+)?"
    r"(?:(?:do not|don['’]t) (?:use|read|access|consult)|without (?:using|reading|accessing)"
    r"|disable|pause|turn off) (?:my |your |any )?(?:saved |long-term )?memor(?:y|ies)"
    r"(?: for this (?:turn|reply|answer))?"
    r")\s*(?=$|[，,。!！:：;；\n]|\.(?![\w./\\-]))",
    re.IGNORECASE,
)


def requests_memory_pause(text: str) -> bool:
    """Only direct user instructions can opt the current turn out of long-term memory."""
    if "记忆" not in text and "memor" not in text.lower():
        return False
    return bool(_PAUSE_MEMORY.search(_QUOTED_TEXT.sub(" ", text)))


_LIMITED_REPLY = re.compile(
    r"(?:只(?:需|要)?|仅|不用|无需|不要)(?:回答|回复|输出|说|确认)"
    r"|\b(?:(?:only|just|do not|don['’]t) (?:reply|respond|answer|output|say|confirm)"
    r"|(?:reply|respond|answer|output|say) (?:with )?(?:only|exactly)"
    r"|no (?:reply|response|confirmation)(?: needed|required)?)\b",
    re.IGNORECASE,
)


def limits_reply(text: str) -> bool:
    """An extra save confirmation can conflict with an explicit output constraint."""
    return bool(_LIMITED_REPLY.search(_QUOTED_TEXT.sub(" ", text)))


# A request for a conclusion first can still require a detailed explanation.
# Look for an explicit condition on *when* to expand the answer.
_DEFER_DETAILS = re.compile(
    r"追问.{0,8}(?:再|才)(?:展开|详述|补充|给.{0,2}细节)|"
    r"\b(?:details?|elaborat\w*|expand)\b.{0,28}\b(?:on request|(?:only |unless |if )(?:I |the user )?ask\w*|"
    r"(?:for |on )?(?:a )?follow[- ]?ups?)\b",
    re.IGNORECASE,
)


def defers_details_until_asked(text: str) -> bool:
    """Recognize a user preference that reserves details for a follow-up."""
    if re.search(r"除非.{0,6}追问", text) and re.search(r"简洁|简短|精简|结论|展开|细节", text):
        return True
    return _DEFER_DETAILS.search(text) is not None


def should_skip_turn_recall(text: str) -> bool:
    """Skip selection for acknowledgements and a few standalone commands."""
    if is_trivial_user_text(text):
        return True
    if "?" in text or "？" in text:
        return False
    command = " ".join(normalize_user_text(text).split())
    return command in {"好", "可以", "行", "yes", "sure"} or _ROUTINE_COMMAND.fullmatch(command) is not None


def declines_storage(text: str) -> bool:
    return bool(_DO_NOT_SAVE.search(_QUOTED_TEXT.sub(" ", text)))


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
    "declines_storage",
    "defers_details_until_asked",
    "is_blank_user_text",
    "is_substantive_user_text",
    "is_trivial_user_text",
    "limits_reply",
    "normalize_user_text",
    "requests_memory_pause",
    "should_skip_turn_recall",
    "user_statements",
]
