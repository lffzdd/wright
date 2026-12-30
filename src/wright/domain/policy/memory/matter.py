"""Rules for matters: when one is out of sight, and when a new one is an old one again."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime

from ...model.memory import Matter
from .lifecycle import parse_time
from .write import decision_similarity, has_remember_intent

PUT_AWAY_DAYS = 60
# Titles are short, so two about the same thing share much of their words.
SAME_MATTER = 0.5

# The whole message, or it names something to look for: "接着上次的", "where were we?".
_GO_ON = re.compile(
    r"(?:那|好|我们|咱们|请)*(?:继续|接着)(?:上次|之前|昨天)?(?:的|没做完的|没聊完的|聊|做|说|来|吧|事|事情|那件事)*"
    r"|(?:我们|咱们|我)?(?:上次|之前|昨天)?(?:的事)?(?:聊|做|说|进行|弄|搞)?到哪(?:儿|里|一步)?了?"
    r"|(?:我)?(?:还)?有(?:什么|哪些)(?:事|事情)?(?:还)?没(?:做完|弄完|办完)的?(?:事|事情)?"
    r"|(?:let['’]?s )?(?:continue|go on|carry on|resume)(?: (?:from|with) (?:last time|where we (?:were|left off)))?"
    r"|where (?:were|are|did) we(?: leave off| up to)?|pick up where we left off|what(?:['’]s| is) (?:still )?(?:open|unfinished)",
)


def asks_to_go_on(text: str) -> bool:
    """Whether the message only asks to go on, without saying with what."""
    plain = " ".join(text.casefold().split()).strip(" ,，。.!！?？~～")
    return bool(plain) and _GO_ON.fullmatch(plain.replace("，", "").replace(",", "")) is not None


_NOTE = re.compile(r"待办|备忘|记下|记个|记上|\bto-?dos?\b|\b(?:note|jot)\b", re.IGNORECASE)


def asks_to_note(texts: Sequence[str]) -> bool:
    """Whether the user asks for something to be noted now, rather than only telling about it."""
    return has_remember_intent(texts) or any(_NOTE.search(text) for text in texts)


def should_put_away(matter: Matter, now: datetime) -> bool:
    moment = parse_time(matter.updated_at or matter.created_at)
    return matter.is_open and moment is not None and (now - moment).days >= PUT_AWAY_DAYS


def same_matter(title: str, matters: Sequence[Matter]) -> Matter | None:
    """The matter that ``title`` most likely names again."""
    scored = [(decision_similarity(title, item.title), item) for item in matters]
    score, found = max(scored, key=lambda pair: pair[0], default=(0.0, None))
    return found if score >= SAME_MATTER else None


__all__ = ["PUT_AWAY_DAYS", "asks_to_go_on", "asks_to_note", "same_matter", "should_put_away"]
