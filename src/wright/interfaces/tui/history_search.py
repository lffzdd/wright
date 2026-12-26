"""Ctrl+R: find an earlier message of this project and put it back into the composer."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import ClassVar

from textual.binding import Binding
from textual.content import Content

from ...domain.gateway.prompt_history import PastPrompt
from .search_list import SearchList, has_words

_SHOWN = 200
_FITS = 45


def matching(prompts: Sequence[PastPrompt], query: str) -> list[PastPrompt]:
    """The prompts with every word of ``query``, newest first."""
    return [prompt for prompt in reversed(prompts) if has_words(prompt.text, query)]


class HistorySearchModal(SearchList):
    TEXTS = "tui.history"
    BINDINGS: ClassVar[list[Binding]] = [
        # As in a shell, the same key again goes further back.
        Binding("ctrl+r", "move(1)", show=False, priority=True),
    ]

    def __init__(self, prompts: Sequence[PastPrompt]) -> None:
        super().__init__()
        self.prompts = prompts

    def find(self, query: str) -> list[PastPrompt]:
        return matching(self.prompts, query)[:_SHOWN]

    def line(self, item: PastPrompt) -> Content:
        try:
            sent = datetime.fromisoformat(item.sent_at).astimezone().strftime("%m-%d %H:%M")
        except ValueError:
            sent = ""
        return Content.assemble((f"{sent:<11}  ", "#6f8196"), " ".join(item.text.split()))

    def preview(self, item: PastPrompt) -> str:
        """All of a message that does not fit on its line in the list."""
        return item.text if "\n" in item.text or len(item.text) > _FITS else ""

    def answer(self, item: PastPrompt) -> str:
        return item.text
