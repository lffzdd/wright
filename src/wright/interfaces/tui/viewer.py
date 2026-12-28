"""One entry of the conversation on the whole screen, with everything its card leaves out.

Like the block viewer of Grok Build: Enter opens it, Esc goes back to where the reader was.
``/`` searches in it, as in ``less``.
"""

from __future__ import annotations

from typing import Any, ClassVar

from rich.cells import cell_len
from rich.segment import Segment
from rich.style import Style
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.message import Message
from textual.screen import ModalScreen
from textual.strip import Strip
from textual.widgets import Input, Static

from ..i18n import t
from .format import key_line

_LOOK_AGAIN_SECONDS = 0.5
_FOUND = Style(color="#141414", bgcolor="#c5a332")
_FOUND_HERE = Style(color="#141414", bgcolor="#ffd75f", bold=True)


class SearchedText(Static):
    """Text that marks what is searched for. It looks at the rows as they are drawn, so it takes any content."""

    class RowsMoved(Message):
        """The text has another height or width, so what was found is elsewhere."""

    def __init__(self) -> None:
        super().__init__("", id="viewer-text", markup=False)
        self._wanted = ""
        self._here = -1

    def on_resize(self) -> None:
        self.post_message(self.RowsMoved())

    def find(self, wanted: str) -> list[int]:
        """Mark the text and tell the rows that have it. Small letters stand for capitals too."""
        self._wanted = wanted
        rows = [row for row in range(self.size.height) if self._places(super(SearchedText, self).render_line(row).text)]
        self.refresh()
        return rows

    def stand_at(self, row: int) -> None:
        self._here = row
        self.refresh()

    def _places(self, text: str) -> list[tuple[int, int]]:
        """Where the text starts and ends, in characters."""
        if not self._wanted:
            return []
        exact = self._wanted != self._wanted.lower()
        # ``lower`` may change the length of a few letters, so those rows are compared as they are.
        smaller = text.lower()
        where = text if exact or len(smaller) != len(text) else smaller
        places, start = [], where.find(self._wanted)
        while start >= 0:
            places.append((start, start + len(self._wanted)))
            start = where.find(self._wanted, start + len(self._wanted))
        return places

    def render_line(self, y: int) -> Strip:
        strip = super().render_line(y)
        text = strip.text
        if not (places := self._places(text)):
            return strip
        style = _FOUND_HERE if y == self._here else _FOUND
        parts, done = [], 0
        for start, end in places:
            left, right = cell_len(text[:start]), cell_len(text[:end])
            found = Segment.apply_style(strip.crop(left, right), post_style=style)  # over the colors of the text
            parts += [strip.crop(done, left), Strip(found)]
            done = right
        return Strip.join([*parts, strip.crop(done, strip.cell_length)])


class EntryViewer(ModalScreen[None]):
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape,q,enter", "close", "Close", show=False),
        Binding("ctrl+y", "copy", "Copy", show=False),
        Binding("space", "page(1)", show=False),
        Binding("g", "edge(False)", show=False),
        Binding("G,shift+g", "edge(True)", show=False),
        Binding("slash", "search", show=False),
        Binding("n", "next_found(1)", show=False),
        Binding("N,shift+n", "next_found(-1)", show=False),
    ]

    def __init__(self, entry: Any) -> None:
        super().__init__()
        self._entry = entry
        self._shown = ""
        self._found: list[int] = []
        self._at = 0

    def compose(self) -> ComposeResult:
        with Vertical(id="viewer"):
            yield Static(self._entry.view_title(), id="viewer-title", markup=False)
            with VerticalScroll(id="viewer-body"):
                yield SearchedText()
            yield Input(placeholder=t("tui.viewer.search"), id="viewer-search")
            yield Static(key_line(t("tui.viewer.hint")), id="viewer-hint")

    def on_mount(self) -> None:
        self.query_one("#viewer-search").display = False
        self.query_one("#viewer-body").focus()
        self._look()
        self.set_interval(_LOOK_AGAIN_SECONDS, self._look)

    def _look(self) -> None:
        """Show the entry as it is now: a command may still be printing."""
        text = self._entry.copy_text()
        if text == self._shown:
            return
        body = self.query_one("#viewer-body", VerticalScroll)
        at_end = bool(self._shown) and body.max_scroll_y > 0 and body.scroll_y >= body.max_scroll_y
        if at_end:
            body.anchor()  # the layout keeps it there; scrolling after a refresh can come before the new text has its height
        self._shown = text
        self.query_one("#viewer-title", Static).update(self._entry.view_title())
        self.query_one("#viewer-text", Static).update(self._entry.view_body())
        if self.query_one("#viewer-search", Input).value:
            self.call_after_refresh(self._find_again)

    # searching --------------------------------------------------------

    def action_search(self) -> None:
        box = self.query_one("#viewer-search", Input)
        box.display = True
        box.focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        """Go to the first place from here on, while typing."""
        self._found = self.query_one(SearchedText).find(event.value)
        top = self.query_one("#viewer-body").scroll_y
        self._at = next((at for at, row in enumerate(self._found) if row >= top), 0)
        self._show_found()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if not event.value:
            self._stop_search()
        self.query_one("#viewer-body").focus()

    def on_searched_text_rows_moved(self) -> None:
        self._find_again()

    def _find_again(self) -> None:
        """There is other text, or its rows moved."""
        if wanted := self.query_one("#viewer-search", Input).value:
            self._found = self.query_one(SearchedText).find(wanted)
            self._at = min(self._at, max(0, len(self._found) - 1))
            self._show_found(go=False)

    def action_next_found(self, step: int) -> None:
        if self._found:
            self._at = (self._at + step) % len(self._found)
            self._show_found()

    def _show_found(self, *, go: bool = True) -> None:
        row = self._found[self._at] if self._found else -1
        self.query_one(SearchedText).stand_at(row)
        wanted = self.query_one("#viewer-search", Input).value
        hint = t("tui.viewer.hint")
        if wanted and self._found:
            hint = t("tui.viewer.found", at=self._at + 1, count=len(self._found))
        elif wanted:
            hint = t("tui.viewer.not_found")
        self.query_one("#viewer-hint", Static).update(key_line(hint))
        body = self.query_one("#viewer-body", VerticalScroll)
        if go and self._found and not body.scroll_y <= row < body.scroll_y + body.size.height:
            body.scroll_to(y=max(0, row - body.size.height // 3), animate=False)

    def _stop_search(self) -> None:
        box = self.query_one("#viewer-search", Input)
        box.value = ""
        box.display = False
        self.query_one("#viewer-body").focus()

    # moving -----------------------------------------------------------

    def action_page(self, step: int) -> None:
        body = self.query_one("#viewer-body", VerticalScroll)
        body.scroll_page_down(animate=False) if step > 0 else body.scroll_page_up(animate=False)

    def action_edge(self, end: bool) -> None:
        body = self.query_one("#viewer-body", VerticalScroll)
        body.anchor() if end else body.scroll_home(animate=False)

    def action_copy(self) -> None:
        self.app.copy_to_clipboard(self._entry.copy_text())
        self.notify(t("tui.copied"), timeout=2)

    def action_close(self) -> None:
        if self.query_one("#viewer-search").display:  # the search first, then the entry
            self._stop_search()
        else:
            self.dismiss(None)


__all__ = ["EntryViewer"]
