"""Recognize direct user instructions about one personal topic."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from ...model.memory import personal_space_id
from ...model.memory.space import personal_slug


@dataclass(frozen=True)
class TopicRequest:
    action: Literal["enter", "resume", "leave", "lookup", "save", "restricted"]
    name: str = ""

    @property
    def space_id(self) -> str:
        return personal_space_id(self.name) if self.name else ""

    def allows_leave(self, current: str) -> bool:
        """Allow confirmation after exit, but never close a different topic."""
        return self.action == "leave" and (not current or not self.name or self.space_id == current)


# A complete leading instruction can be followed by the question or fact.
# Neither a bare topic mention nor text quoted as an example is an instruction.
_PREFIX = r"^(?:请\s*)?(?:帮我\s*)?"
_NAME = r'(?:「([^」\n]{1,60})」|“([^”\n]{1,60})”|"([^"\n]{1,60})"|([\w.-]{1,60}?))'
_TOPIC = r"\s*(?:这个)?(?:个人空间|个人话题|话题|空间)"
# A dot inside a filename is not a sentence boundary.
_END = r"(?=$|[，。！？,!?:：;；]|\.(?![\w./\\-]))"
_EN = r"^(?:please )?"
_EN_TOPIC = r"(?:the )?([\w.-]+(?: [\w.-]+){0,5}?) (?:personal )?(?:space|topic)"
_CHAT = rf"{_PREFIX}(?:我们|咱们)?(?:先)?"
_EN_CHAT = rf"{_EN}(?:let['’]s )?"
_EN_NAME = r"([\w.-]+?(?: [\w.-]+?){0,5}?)"
_LEAVE = re.compile(
    rf"{_CHAT}(?:退出(?:当前)?(?:个人)?(?:空间|话题)|不聊这个(?:话题)?了"
    rf"|(?:切回|回到)(?:当前)?(?:工作|项目|仓库|代码)(?:(?:这个|的)?话题)?)吧?{_END}"
    rf"|{_EN_CHAT}(?:leave (?:the )?(?:current )?(?:personal )?(?:topic|space)"
    rf"|(?:(?:get|go) )?back to (?:the )?(?:project|code|coding)){_END}",
    re.IGNORECASE,
)
_ENTER = re.compile(
    rf"{_PREFIX}(?:进入|打开|切到|切换到|切回|(?:新开|新建|创建|开)(?:一?个)?(?:新的?)?(?:叫)?)\s*{_NAME}{_TOPIC}{_END}"
    rf"|{_EN}(?:open|enter|switch to|(?:start|create|make)(?: a(?: new)?)?) {_EN_TOPIC}{_END}",
    re.IGNORECASE,
)
_NAMED_LEAVE = re.compile(
    rf"{_CHAT}不聊\s*{_NAME}(?:这个话题|话题)?了吧?{_END}"
    rf"|{_EN_CHAT}stop talking about {_EN_NAME}{_END}",
    re.IGNORECASE,
)
_RESUME = re.compile(
    rf"{_CHAT}(?:继续聊|接着聊|聊聊|聊回)\s*{_NAME}(?:这个话题|话题)?吧?{_END}"
    rf"|{_CHAT}回到\s*{_NAME}{_TOPIC}吧?{_END}"
    rf"|{_EN_CHAT}(?:talk about|get back to|continue discussing) {_EN_NAME}{_END}",
    re.IGNORECASE,
)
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
# Said to a topic, as in "travel topic: the visa came". Only one that exists is opened by it.
_SPOKEN_TO = re.compile(rf"^{_NAME}(?:个人话题|话题)[:：]|^{_EN_NAME} topic:", re.IGNORECASE)
_RESTRICTED = re.compile(
    r"不要|禁止|别(?:搜|查|打开|进入|读|用|调|切|翻|看)|不用.{0,8}(?:记忆|记录)"
    r"|\b(?:do not|don['’]t|never|without (?:using|reading|opening|accessing))\b",
    re.IGNORECASE,
)


def topic_request(text: str) -> TopicRequest | None:
    text = text.strip()
    if _LEAVE.match(text):
        return TopicRequest("leave")
    for pattern, action in (
        (_NAMED_LEAVE, "leave"),
        (_ENTER, "enter"),
        (_RESUME, "resume"),
        (_LOOKUP, "lookup"),
        (_SAVE, "save"),
        (_SPOKEN_TO, "resume"),
    ):
        match = pattern.match(text)
        if match:
            # No access grant. Keep this conversation out of project history
            # even though there will be no space switch or tool execution.
            if action not in ("save", "leave") and _RESTRICTED.search(text):
                return TopicRequest("restricted")
            name = next(group for group in match.groups() if group).strip()
            if (
                not personal_slug(name)
                or not re.fullmatch(r"[\w.-]+(?: [\w.-]+)*", name)
                or len(name) > 60
            ):
                return None
            return TopicRequest(action, name)
    return None
