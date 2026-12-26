"""Ctrl+P: everything Wright can be told to do, found by what it does and not only by its name.

Like the command palette of Grok Build. The menu behind ``/`` completes a name that is known already.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import ClassVar

from textual.binding import Binding
from textual.content import Content

from ...application.session.dispatch import SlashCommand
from ..i18n import t
from .search_list import SearchList, has_words
from .styles import GRAY

# What only a key does, with the action of the app behind it.
_KEYS = (
    ("Ctrl+R", "search_history"),
    ("Ctrl+O", "toggle_tools"),
    ("Ctrl+T", "toggle_plan"),
    ("Ctrl+L", "scroll_end"),
    ("Ctrl+G", "edit_message"),
    ("Ctrl+S", "set_aside"),
)
_NAME_WIDTH = 16


@dataclass(frozen=True)
class PaletteItem:
    name: str
    description: str
    action: str = ""
    command: SlashCommand | None = None


def palette_items(commands: Sequence[SlashCommand]) -> list[PaletteItem]:
    return [
        *(PaletteItem(command.name, " ".join(command.description.split()), command=command) for command in commands),
        *(PaletteItem(key, t(f"tui.palette.{action}"), action=action) for key, action in _KEYS),
    ]


class PaletteModal(SearchList):
    TEXTS = "tui.palette"
    BINDINGS: ClassVar[list[Binding]] = [Binding("ctrl+p", "cancel", show=False, priority=True)]

    def __init__(self, items: Sequence[PaletteItem]) -> None:
        super().__init__()
        self._items = items

    def find(self, query: str) -> list[PaletteItem]:
        """Those with every word. A name that starts with it comes before a mention in a description."""
        start = query.strip().casefold().lstrip("/")
        found = [item for item in self._items if has_words(f"{item.name} {item.description}", query)]
        return sorted(found, key=lambda item: not item.name.casefold().lstrip("/").startswith(start))

    def line(self, item: PaletteItem) -> Content:
        return Content.assemble(f"{item.name:<{_NAME_WIDTH}} ", (item.description, GRAY))
