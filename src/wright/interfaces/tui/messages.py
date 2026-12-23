"""Textual messages posted by the TUI renderer."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from rich.text import Text
from textual.message import Message

from .view_models import ToolView


class RendererMessage(Message):
    """Something a renderer drew. ``source`` tells the App which session it came from."""

    source: Any = None

    @property
    def outdated(self) -> bool:
        """Whether its renderer was let go of while the message waited in the queue."""
        return self.source is not None and self.source.closed


class StreamRefresh(RendererMessage):
    """Coalesced stream update; App reads renderer.content / reasoning."""


class DraftFreeze(RendererMessage):
    """Current assistant draft should stop accepting deltas."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.text = text


class ToolUpsert(RendererMessage):
    def __init__(self, tool: ToolView) -> None:
        super().__init__()
        self.tool = replace(tool)  # the renderer goes on changing its own


class FinalAnswer(RendererMessage):
    def __init__(self, text: str) -> None:
        super().__init__()
        self.text = text


class RequestUsage(RendererMessage):
    def __init__(self, text: str) -> None:
        super().__init__()
        self.text = text


class TaskUsage(RendererMessage):
    def __init__(self, summary: str, detail: str) -> None:
        super().__init__()
        self.summary = summary
        self.detail = detail


class TurnBegin(RendererMessage):
    pass


class SystemNotice(RendererMessage):
    def __init__(self, text: str | Text) -> None:
        super().__init__()
        self.text = text


class UserMessage(RendererMessage):
    """A message someone sent from another window."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.text = text


class SessionChanged(RendererMessage):
    """What is drawn no longer continues the session, which has to be drawn again."""


class InteractionNeeded(Message):
    pass


class TerminalWrite(Message):
    """An escape sequence for the terminal itself, such as a notification."""

    def __init__(self, sequence: str) -> None:
        super().__init__()
        self.sequence = sequence


class StatusChanged(RendererMessage):
    pass


class AgentEventNotice(RendererMessage):
    def __init__(self, data: dict[str, Any], text: str) -> None:
        super().__init__()
        self.data = data
        self.text = text
