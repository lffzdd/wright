"""Ctrl+R: find an earlier message of this project and put it back into the composer."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import ClassVar

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.content import Content
from textual.screen import ModalScreen
from textual.widgets import Input, OptionList, Static

from ...domain.gateway.prompt_history import PastPrompt
from ..i18n import t
from .format import key_line

_SHOWN = 200
_FITS = 45


def matching(prompts: Sequence[PastPrompt], query: str) -> list[PastPrompt]:
    """The prompts with every word of ``query``, newest first."""
    words = query.casefold().split()
    return [prompt for prompt in reversed(prompts) if all(word in prompt.text.casefold() for word in words)]


class HistorySearchModal(ModalScreen[str | None]):
    """Typing narrows the list; the keys move in it while the field keeps the focus."""

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "cancel", "Cancel", show=False),
        Binding("up", "move(-1)", show=False, priority=True),
        Binding("down", "move(1)", show=False, priority=True),
        # As in a shell, the same key again goes further back.
        Binding("ctrl+r", "move(1)", show=False, priority=True),
    ]

    def __init__(self, prompts: Sequence[PastPrompt]) -> None:
        super().__init__()
        self.prompts = prompts
        self._found: list[PastPrompt] = []

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Static(t("tui.history.title"), classes="dialog-title")
            yield Input(placeholder=t("tui.history.placeholder"), id="history-query")
            yield OptionList(id="history-list", markup=False)
            yield Static("", id="history-preview", markup=False)
            yield Static(key_line(t("tui.history.hint")), classes="dialog-hint")

    def on_mount(self) -> None:
        self.query_one(OptionList).can_focus = False
        self._search("")
        self.query_one(Input).focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        self._search(event.value)

    def _search(self, query: str) -> None:
        self._found = matching(self.prompts, query)[:_SHOWN]
        choices = self.query_one(OptionList)
        choices.clear_options()
        choices.add_options([_line(prompt) for prompt in self._found])
        choices.highlighted = 0 if self._found else None
        self._preview()

    def _preview(self) -> None:
        """All of a message that does not fit on its line in the list."""
        index = self.query_one(OptionList).highlighted
        text = self._found[index].text if index is not None and self._found else t("tui.history.none")
        if index is not None and "\n" not in text and len(text) <= _FITS:
            text = ""
        self.query_one("#history-preview", Static).update(text)

    def action_move(self, offset: int) -> None:
        choices = self.query_one(OptionList)
        if choices.highlighted is None:
            return
        choices.highlighted = min(max(choices.highlighted + offset, 0), len(self._found) - 1)
        self._preview()

    def on_input_submitted(self, _event: Input.Submitted) -> None:
        index = self.query_one(OptionList).highlighted
        if index is not None:
            self.dismiss(self._found[index].text)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self._found[event.option_index].text)

    def action_cancel(self) -> None:
        self.dismiss(None)


def _line(prompt: PastPrompt) -> Content:
    try:
        sent = datetime.fromisoformat(prompt.sent_at).astimezone().strftime("%m-%d %H:%M")
    except ValueError:
        sent = ""
    return Content.assemble((f"{sent:<11}  ", "#6f8196"), " ".join(prompt.text.split()))
