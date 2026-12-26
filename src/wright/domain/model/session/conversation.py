"""Conversation parts, user input, and message records for Session."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, TypeAlias

MessageId: TypeAlias = str


@dataclass(frozen=True)
class TextPart:
    text: str
    type: Literal["text"] = "text"

    def to_dict(self) -> dict[str, str]:
        return {"type": self.type, "text": self.text}


@dataclass(frozen=True)
class ImagePart:
    attachment_id: str
    detail: Literal["auto", "low", "high"] = "auto"
    type: Literal["image"] = "image"

    def to_dict(self) -> dict[str, str]:
        return {
            "type": self.type,
            "attachment_id": self.attachment_id,
            "detail": self.detail,
        }


ConversationPart = TextPart | ImagePart


@dataclass(frozen=True)
class UserTurnInput:
    prompt: str
    attachment_ids: tuple[str, ...] = ()


@dataclass
class ConversationMessage:
    role: Literal["system", "developer", "user", "assistant", "tool"]
    parts: list[ConversationPart] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    tool_call_id: str | None = None
    reasoning: str = ""
    provider_state: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        value: dict[str, Any] = {
            "role": self.role,
            "content": "".join(part.text for part in self.parts if isinstance(part, TextPart)),
            "parts": [part.to_dict() for part in self.parts],
        }
        image_ids = [part.attachment_id for part in self.parts if isinstance(part, ImagePart)]
        if image_ids:
            value["attachments"] = image_ids
        if self.tool_calls:
            value["tool_calls"] = self.tool_calls
        if self.tool_call_id:
            value["tool_call_id"] = self.tool_call_id
        if self.reasoning:
            value["reasoning"] = self.reasoning
        if self.provider_state:
            value["provider_state"] = self.provider_state
        return value


# A user message that starts a turn, and one the user sent while that turn was
# running. Both are user-authored; only the first marks a turn boundary.
USER_INPUT_SOURCE = "user_input"
USER_INTERJECTION_SOURCE = "user_interjection"
# What ended in the background while a turn ran, added to that turn.
BACKGROUND_NOTICE_SOURCE = "background_notice"
USER_AUTHORED_SOURCES = frozenset({USER_INPUT_SOURCE, USER_INTERJECTION_SOURCE})
# A summary of everything before it. Requests start from the latest one; the
# records it replaced stay in the transcript.
COMPACT_SUMMARY_SOURCE = "compact_summary"
COMPACT_SUMMARY_HEADER = (
    "This conversation was compacted. The summary below replaces the earlier messages; "
    "continue the work from it."
)
_SUMMARY_OPEN = "<conversation-summary>\n"
_SUMMARY_CLOSE = "\n</conversation-summary>"


def compact_summary_message(summary: str, carried_over: str = "") -> str:
    """The content of the record that stands in for everything before it.

    ``carried_over`` comes first, word for word, so that the summary has the last word on
    what is done. It is not part of ``compact_summary_text``.
    """
    # The first opening tag starts the summary, so the text before it must not hold one.
    for tag in (_SUMMARY_OPEN.strip(), _SUMMARY_CLOSE.strip()):
        carried_over = carried_over.replace(tag, "")
    before = f"{carried_over}\n\n" if carried_over else ""
    return f"{COMPACT_SUMMARY_HEADER}\n\n{before}{_SUMMARY_OPEN}{summary}{_SUMMARY_CLOSE}"


def compact_summary_text(content: str) -> str:
    """The summary itself from a summary record's content."""
    start = content.find(_SUMMARY_OPEN)
    end = content.rfind(_SUMMARY_CLOSE)
    return content[start + len(_SUMMARY_OPEN):end] if start >= 0 and end > start else content


@dataclass
class MessageRecord:
    id: MessageId
    message: dict[str, Any]
    source: str = "system_feedback"


__all__ = [
    "BACKGROUND_NOTICE_SOURCE",
    "COMPACT_SUMMARY_HEADER",
    "COMPACT_SUMMARY_SOURCE",
    "USER_AUTHORED_SOURCES",
    "USER_INPUT_SOURCE",
    "USER_INTERJECTION_SOURCE",
    "ConversationMessage",
    "ConversationPart",
    "ImagePart",
    "MessageId",
    "MessageRecord",
    "TextPart",
    "UserTurnInput",
    "compact_summary_message",
    "compact_summary_text",
]
