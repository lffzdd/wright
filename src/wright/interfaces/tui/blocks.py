"""Transcript widgets for messages, reasoning, and tool cards.

Text from the model, tools and files is shown as it is: read as Textual
markup, a ``[/x]`` in it would end the whole program.
"""

from __future__ import annotations

import time
from typing import Any

from rich.text import Text
from textual.content import Content
from textual.message import Message
from textual.widgets import Collapsible, Static

from ...domain.model.session.user_command import is_user_command_id
from ..i18n import t
from ..rendering.activity import duration_text
from ..rendering.agents import agent_line, agent_reason, agent_state
from ..rendering.contracts import TURN_FAILED
from .format import (
    _display_diff,
    _format_assistant_text,
    _tool_body,
    _tool_class,
    _tool_title,
    call_text,
    row_title,
)
from .styles import GRAY, SOFT, VIOLET
from .view_models import ToolView

_OPEN_DIFF_LINES = 30
# A longer message, such as one with a pasted log, shows its beginning and end: the question is in one of them.
_OPEN_MESSAGE_LINES = 15
_OPEN_MESSAGE_LENGTH = 2000
_MESSAGE_EDGE_LINES = 5
_MESSAGE_EDGE_LENGTH = 500


class UserBlock(Static):
    def __init__(self, text: str, *, command_id: str = "") -> None:
        self._text = text
        self._open = False
        self._waiting = False
        self.command_id = command_id
        super().__init__(self._drawn(), classes="msg user")

    def on_mount(self) -> None:
        """The first message takes the place of the welcome page."""
        if self.parent is not None and self.parent.has_class("empty"):
            self.parent.remove_class("empty")
            self.parent.query(".welcome").remove()

    def show_waiting(self, waiting: bool) -> None:
        """Say that the message is still in the queue."""
        if waiting != self._waiting:
            self._waiting = waiting
            self.set_class(waiting, "waiting")
            self.update(self._drawn())

    def _drawn(self) -> Content:
        drawn = self._message()
        return Content.assemble(drawn, "\n", (t("tui.message.waiting"), "dim")) if self._waiting else drawn

    def _message(self) -> Content:
        lines = self._text.splitlines()
        mark = ("❯ ", SOFT)
        if len(lines) <= _OPEN_MESSAGE_LINES and len(self._text) <= _OPEN_MESSAGE_LENGTH:
            return Content.assemble(mark, self._text)
        label = t("tui.message.less") if self._open else t("tui.message.more")
        toggle = Content.from_markup("\n[dim @click=toggle]$label[/]", label=label)
        if self._open:
            return Content.assemble(mark, self._text, toggle)
        start = "\n".join(lines[:_MESSAGE_EDGE_LINES])[:_MESSAGE_EDGE_LENGTH]
        end = "\n".join(lines[-_MESSAGE_EDGE_LINES:])[-_MESSAGE_EDGE_LENGTH:]
        return Content.assemble(mark, start, toggle, "\n", end)

    def action_toggle(self) -> None:
        self.fold(None)

    def fold(self, close: bool | None) -> None:
        self._open = not self._open if close is None else not close
        self.update(self._drawn())

    def copy_text(self) -> str:
        return self._text

    def view_title(self) -> Content:
        return row_title("done", t("tui.viewer.message"), "")

    def view_body(self) -> Any:
        return Text(self._text)


class AssistantBlock(Static):
    def __init__(self, text: str = "", *, draft: bool = False) -> None:
        classes = "msg assistant draft" if draft else "msg assistant"
        self._text = text
        super().__init__(_format_assistant_text(text, draft=draft), classes=classes, markup=False)

    def set_draft(self, text: str) -> None:
        self._text = text
        self.set_classes("msg assistant draft")
        self.update(_format_assistant_text(text, draft=True))

    def set_final(self, text: str) -> None:
        self._text = text
        self.set_classes("msg assistant")
        self.update(_format_assistant_text(text, draft=False))

    def copy_text(self) -> str:
        return self._text

    def view_title(self) -> Content:
        return row_title("running" if self.has_class("draft") else "done", t("tui.viewer.answer"), "")

    def view_body(self) -> Any:
        return _format_assistant_text(self._text, draft=self.has_class("draft"))


def fold_in_place(card: Collapsible, collapsed: bool) -> None:
    """Open or close a card without the scrolling that a reader's click on it causes."""
    card.set_reactive(Collapsible.collapsed, collapsed)
    card.set_class(collapsed, "-collapsed")
    for title in card.query("CollapsibleTitle"):
        title.collapsed = collapsed


class Card(Collapsible):
    """One line that opens. The mark in its title stands for the state, so there is no arrow."""

    class Clicked(Message):
        """The title keeps a click to itself. Cards also open by themselves, which is no click."""

        def __init__(self, card: Card) -> None:
            super().__init__()
            self.card = card

    def __init__(self, body: Static, title: Content, *, collapsed: bool, classes: str) -> None:
        super().__init__(
            body, title=title, collapsed=collapsed, collapsed_symbol="", expanded_symbol="", classes=classes,
        )

    def on_mount(self) -> None:
        # The conversation is walked entry by entry, so its titles are no stops of their own.
        for title in self.query("CollapsibleTitle"):
            title.can_focus = False

    def on_collapsible_title_toggle(self) -> None:
        self.post_message(self.Clicked(self))

    def view_title(self) -> Content:
        title = self.title
        return title if isinstance(title, Content) else Content(str(title))


class ReasoningBlock(Card):
    """A visible, in-place view of the model's streamed reasoning."""

    def __init__(self, text: str = "", *, collapsed: bool = False) -> None:
        self._body = Static(text or "…", classes="reasoning-body", markup=False)
        self._started = time.monotonic()
        self._seconds: float | None = None
        self.ended = bool(text)
        self._text = text
        super().__init__(self._body, self._heading(), collapsed=collapsed, classes="reasoning")

    def _heading(self) -> Content:
        if not self.ended:
            label = t("tool.thinking_now")
        elif self._seconds is None:  # from an earlier run, which did not note the time
            label = t("tool.thinking")
        else:
            label = t("tool.thought_for", time=duration_text(self._seconds))
        return Content.assemble(("◆ ", GRAY if self.ended else VIOLET), (label, GRAY))

    def finish(self) -> None:
        """The model went on to its answer or a tool: only the time stays in sight."""
        if not self.ended:
            self.ended, self._seconds = True, time.monotonic() - self._started
            self.title = self._heading()
            fold_in_place(self, True)

    def update_reasoning(self, text: str) -> None:
        self._text = text
        self._body.update(text or "…")

    def copy_text(self) -> str:
        return self._text

    def view_body(self) -> Any:
        return Text(self._text)

    def refresh_language(self) -> None:
        self.title = self._heading()

class SubagentBlock(Card):
    """One delegated agent. It stands for the call that started it and follows what the agent does."""

    def __init__(self, event: dict[str, Any]) -> None:
        self._event = event
        self._body = Static(self._details(event), classes="tool-body", markup=False)
        super().__init__(
            self._body,
            self._heading(event),
            collapsed=not agent_reason(event),
            classes=f"tool {agent_state(event)}",
        )

    @staticmethod
    def _heading(event: dict[str, Any]) -> Content:
        name, _, rest = agent_line(event).partition(" · ")
        return row_title(agent_state(event), name, rest)

    @staticmethod
    def _details(event: dict[str, Any]) -> Text:
        parts = [Text(str(event.get("task") or ""), style="dim")]
        if result := str(event.get("result") or ""):
            parts.append(Text(result))
        if reason := agent_reason(event):
            parts.append(Text(reason, style="bold red"))
        return Text("\n\n").join(part for part in parts if part.plain)

    def copy_text(self) -> str:
        return f"{self.title}\n\n{self._details(self._event)}"

    def view_body(self) -> Any:
        return self._details(self._event)

    def apply(self, event: dict[str, Any]) -> None:
        self._event = event
        self.title = self._heading(event)
        for state in ("running", "done", "error"):
            self.set_class(state == agent_state(event), state)
        self._body.update(self._details(event))

class SystemBlock(Static):
    def __init__(self, text: str | Text, *, code: str = "") -> None:
        super().__init__(text, classes="msg system failed" if code == TURN_FAILED else "msg system", markup=False)
        self._text = str(text)
        self.code = code

    def copy_text(self) -> str:
        return self._text

    def view_title(self) -> Content:
        return row_title("error" if self.code == TURN_FAILED else "done", t("tui.viewer.notice"), "")

    def view_body(self) -> Any:
        return Text(self._text)

class TaskUsageBlock(Static):
    """Ends a turn: how long it took and what it used."""

    def __init__(self, summary: str, detail: str) -> None:
        super().__init__(summary, classes="usage", markup=False)
        self.tooltip = detail

def _shows_change(tool: ToolView) -> bool:
    """Whether the card opens by itself: a short file change, or what the person asked to see with ``!``."""
    if is_user_command_id(tool.key):
        return True
    patch = _display_diff(tool)
    return tool.status == "done" and bool(patch) and patch.count("\n") <= _OPEN_DIFF_LINES


class ToolBlock(Card):
    def __init__(self, tool: ToolView) -> None:
        self._body = Static(_tool_body(tool), classes="tool-body")
        super().__init__(
            self._body,
            _tool_title(tool),
            collapsed=not _shows_change(tool),
            classes=f"tool {_tool_class(tool)}",
        )
        self.tool_key = tool.key
        self.tool = tool
        self.group: Any = None  # the row this one is folded into
        self._change_shown = _shows_change(tool)

    def apply(self, tool: ToolView) -> None:
        self.tool = tool
        self.tool_key = tool.key
        self.title = _tool_title(tool)
        # The state is one class among others: replacing them all would open the card.
        for state in ("running", "awaiting", "done", "error"):
            self.set_class(state == _tool_class(tool), state)
        if _shows_change(tool) and not self._change_shown:
            self._change_shown = True
            fold_in_place(self, False)
        self._body.update(_tool_body(tool))
        if self.group is not None:
            self.group.draw()

    def copy_text(self) -> str:
        return call_text(self.tool)

    def view_body(self) -> Any:
        return _tool_body(self.tool, whole=True)
