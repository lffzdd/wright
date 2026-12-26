"""One entry of the conversation on the whole screen, with everything its card leaves out.

Like the block viewer of Grok Build: Enter opens it, Esc goes back to where the reader was.
"""

from __future__ import annotations

from typing import Any, ClassVar

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from ..i18n import t
from .format import key_line

_LOOK_AGAIN_SECONDS = 0.5


class EntryViewer(ModalScreen[None]):
    BINDINGS: ClassVar[list[Binding]] = [
        Binding("escape,q,enter", "close", "Close", show=False),
        Binding("ctrl+y", "copy", "Copy", show=False),
        Binding("space", "page(1)", show=False),
        Binding("g", "edge(False)", show=False),
        Binding("G,shift+g", "edge(True)", show=False),
    ]

    def __init__(self, entry: Any) -> None:
        super().__init__()
        self._entry = entry
        self._shown = ""

    def compose(self) -> ComposeResult:
        with Vertical(id="viewer"):
            yield Static(self._entry.view_title(), id="viewer-title", markup=False)
            with VerticalScroll(id="viewer-body"):
                yield Static("", id="viewer-text", markup=False)
            yield Static(key_line(t("tui.viewer.hint")), id="viewer-hint")

    def on_mount(self) -> None:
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
        self._shown = text
        self.query_one("#viewer-title", Static).update(self._entry.view_title())
        self.query_one("#viewer-text", Static).update(self._entry.view_body())
        if at_end:
            body.scroll_end(animate=False)

    def action_page(self, step: int) -> None:
        body = self.query_one("#viewer-body", VerticalScroll)
        body.scroll_page_down(animate=False) if step > 0 else body.scroll_page_up(animate=False)

    def action_edge(self, end: bool) -> None:
        body = self.query_one("#viewer-body", VerticalScroll)
        body.scroll_end(animate=False) if end else body.scroll_home(animate=False)

    def action_copy(self) -> None:
        self.app.copy_to_clipboard(self._entry.copy_text())
        self.notify(t("tui.copied"), timeout=2)

    def action_close(self) -> None:
        self.dismiss(None)


__all__ = ["EntryViewer"]
