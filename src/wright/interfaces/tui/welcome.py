"""What an empty session shows: the version, a few things to ask for, and where the rest is."""

from __future__ import annotations

from rich.cells import cell_len
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.content import Content
from textual.message import Message
from textual.widgets import Static

from ... import __version__
from ..i18n import t
from .styles import GRAY, TEXT

_LOGO = "██╗    ██╗\n██║    ██║\n██║ █╗ ██║\n██║███╗██║\n╚███╔███╔╝\n ╚══╝╚══╝"
_LOGO_WIDTH = 84  # narrower windows leave the room to the menu
_PROMPTS = ("explain", "test", "review")
_KEYS = (("resume", "/resume"), ("model", "/model"), ("help", "/help"))


class WelcomeRow(Static):
    """A line that a click puts to use. ``key`` is what to type for it, at the right edge."""

    class Chosen(Message):
        def __init__(self, text: str, *, send: bool) -> None:
            super().__init__()
            self.text = text
            self.send = send

    def __init__(self, label: str, key: str = "", *, classes: str = "") -> None:
        super().__init__(classes=classes, markup=False)
        self.label, self.key = label, key

    def render(self) -> Content:
        gap = " " * max(2, self.content_size.width - cell_len(self.label) - cell_len(self.key)) if self.key else ""
        return Content.assemble((self.label, f"bold {TEXT}" if self.key else TEXT), gap, (self.key, GRAY))

    def on_click(self) -> None:
        self.post_message(self.Chosen(self.key or self.label, send=bool(self.key)))


class Welcome(Horizontal):
    def __init__(self, newer: str = "") -> None:
        super().__init__(classes="welcome")
        self._newer = newer

    def compose(self) -> ComposeResult:
        with Horizontal(id="welcome-box"):
            yield Static(_LOGO, id="welcome-logo", markup=False)
            with Vertical(id="welcome-menu"):
                yield Static(Content.assemble(("Wright", f"bold {TEXT}"), f"  {__version__}"))
                if self._newer:
                    yield Static(t("cli.update.notice", version=self._newer), markup=False)
                yield Static(t("tui.welcome"), classes="welcome-head", markup=False)
                for name in _PROMPTS:
                    yield WelcomeRow(t(f"tui.welcome.{name}"))
                for number, (name, key) in enumerate(_KEYS):
                    yield WelcomeRow(t(f"tui.welcome.{name}"), key, classes="" if number else "first-key")

    def on_resize(self) -> None:
        self.query_one("#welcome-logo").display = self.app.size.width >= _LOGO_WIDTH
