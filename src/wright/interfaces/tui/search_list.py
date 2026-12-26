"""A list to search by typing, for what is too much to walk through."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, ClassVar

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.content import Content
from textual.screen import ModalScreen
from textual.widgets import Input, OptionList, Static

from ..i18n import t
from .format import key_line


def has_words(text: str, query: str) -> bool:
    """Whether every word of ``query`` is somewhere in ``text``."""
    text = text.casefold()
    return all(word in text for word in query.casefold().split())


class SearchList(ModalScreen[Any]):
    """Typing narrows the list; the keys move in it while the field keeps the focus."""

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape", "cancel", "Cancel", show=False),
        Binding("up", "move(-1)", show=False, priority=True),
        Binding("down", "move(1)", show=False, priority=True),
    ]
    # The catalog has ``title``, ``placeholder``, ``none`` and ``hint`` under this name.
    TEXTS: ClassVar[str]

    def __init__(self) -> None:
        super().__init__()
        self._found: Sequence[Any] = []

    def find(self, query: str) -> Sequence[Any]:
        raise NotImplementedError

    def line(self, item: Any) -> Content:
        raise NotImplementedError

    def preview(self, item: Any) -> str:
        """More about the chosen item, below the list."""
        return ""

    def answer(self, item: Any) -> Any:
        """What the screen gives back for the chosen item."""
        return item

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Static(t(f"{self.TEXTS}.title"), classes="dialog-title")
            yield Input(placeholder=t(f"{self.TEXTS}.placeholder"), id="search-query")
            yield OptionList(id="search-list", markup=False)
            yield Static("", id="search-preview", markup=False)
            yield Static(key_line(t(f"{self.TEXTS}.hint")), classes="dialog-hint")

    def on_mount(self) -> None:
        self.query_one(OptionList).can_focus = False
        self._search("")
        self.query_one(Input).focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        self._search(event.value)

    def _search(self, query: str) -> None:
        self._found = self.find(query)
        choices = self.query_one(OptionList)
        choices.clear_options()
        choices.add_options([self.line(item) for item in self._found])
        choices.highlighted = 0 if self._found else None
        self._preview()

    def _preview(self) -> None:
        index = self.query_one(OptionList).highlighted
        text = self.preview(self._found[index]) if index is not None and self._found else t(f"{self.TEXTS}.none")
        self.query_one("#search-preview", Static).update(text)

    def action_move(self, offset: int) -> None:
        choices = self.query_one(OptionList)
        if choices.highlighted is None:
            return
        choices.highlighted = min(max(choices.highlighted + offset, 0), len(self._found) - 1)
        self._preview()

    def on_input_submitted(self, _event: Input.Submitted) -> None:
        index = self.query_one(OptionList).highlighted
        if index is not None:
            self.dismiss(self.answer(self._found[index]))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self.answer(self._found[event.option_index]))

    def action_cancel(self) -> None:
        self.dismiss(None)
