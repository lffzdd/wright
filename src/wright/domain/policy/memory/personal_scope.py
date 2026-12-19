"""Recognize direct user instructions about one personal topic."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from ...model.memory import personal_space_id


@dataclass(frozen=True)
class TopicRequest:
    action: Literal["enter", "resume", "leave", "lookup", "save"]
    name: str = ""

    @property
    def space_id(self) -> str:
        return personal_space_id(self.name) if self.name else ""


# A complete leading instruction can be followed by the question or fact.
# Neither a bare topic mention nor text quoted as an example is an instruction.
_PREFIX = r"^(?:请\s*)?(?:帮我\s*)?"
_NAME = r'(?:「([^」\n]{1,60})」|“([^”\n]{1,60})”|"([^"\n]{1,60})"|([\w.-]{1,60}?))'
_TOPIC = r"\s*(?:这个)?(?:个人空间|个人话题|话题|空间)"
_END = r"(?=$|[，。！？,.!?:：;；])"
_EN = r"^(?:please )?"
_EN_TOPIC = r"(?:the )?([\w.-]+(?: [\w.-]+){0,5}?) (?:personal )?(?:space|topic)"
_LEAVE = re.compile(
    rf"{_PREFIX}(?:退出(?:当前)?(?:个人)?(?:空间|话题)|(?:切回|回到)(?:当前)?(?:工作|项目|仓库)(?:的?话题)?){_END}"
    rf"|{_EN}(?:leave (?:the )?(?:current )?(?:personal )?(?:topic|space)|back to (?:the )?project){_END}",
    re.IGNORECASE,
)
_ENTER = re.compile(
    rf"{_PREFIX}(?:进入|打开|切到|切换到|切回)\s*{_NAME}{_TOPIC}{_END}"
    rf"|{_EN}(?:open|enter|switch to) {_EN_TOPIC}{_END}",
    re.IGNORECASE,
)
_RESUME = re.compile(rf"{_PREFIX}继续聊\s*{_NAME}(?:这个话题|话题)?{_END}")
_LOOKUP = re.compile(
    rf"{_PREFIX}(?:查|搜|查找|搜索|看看|查询)(?:一下|下)?\s*{_NAME}"
    rf"(?:{_TOPIC}(?:里|中)?的?\s*(?:记录|记忆)|记录){_END}"
    rf"|{_EN}(?:search|check|look up) (?:memory |memories )?in {_EN_TOPIC}(?: for\b|{_END})",
    re.IGNORECASE,
)
_SAVE = re.compile(
    rf"{_PREFIX}(?:把(?:这个|这条|这件事))?(?:记|保存|存)(?:到|在|入)\s*{_NAME}{_TOPIC}(?:里|中)?{_END}"
    rf"|{_EN}(?:save|remember) (?:this )?(?:in|to) {_EN_TOPIC}{_END}",
    re.IGNORECASE,
)
_RESTRICTED = re.compile(
    r"不要|禁止|别搜|别查|别打开|别进入|\b(?:do not|don't|never)\b", re.IGNORECASE
)


def topic_request(text: str) -> TopicRequest | None:
    text = text.strip()
    if _LEAVE.match(text):
        return TopicRequest("leave")
    for pattern, action in (
        (_ENTER, "enter"),
        (_RESUME, "resume"),
        (_LOOKUP, "lookup"),
        (_SAVE, "save"),
    ):
        match = pattern.match(text)
        if match:
            # A negative preference in the fact does not change its destination.
            if action != "save" and _RESTRICTED.search(text):
                return None
            name = next(group for group in match.groups() if group).strip()
            if (
                not name
                or not re.fullmatch(r"[\w.-]+(?: [\w.-]+)*", name)
                or len(name) > 60
            ):
                return None
            return TopicRequest(action, name)
    return None
