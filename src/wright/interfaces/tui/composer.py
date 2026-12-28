"""Multiline chat composer. Enter submits, up and down recall, slash keys navigate completions."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any, ClassVar

from textual.binding import Binding
from textual.events import Key, Paste
from textual.message import Message
from textual.widgets import TextArea

from ..i18n import error_text, t
from ..pasted_images import PastedImages, dropped_images
from ..pasted_text import PastedTexts, marker_length


class MultilineComposer(TextArea):
    """A chat composer that grows with its content and submits on Enter."""

    # Windows Terminal keeps ctrl+v for itself.
    BINDINGS: ClassVar = [
        Binding("ctrl+v,alt+v", "paste", "Paste", show=False),
        Binding("ctrl+s,alt+s", "stash", "Set aside", show=False),
    ]

    _MIN_VISIBLE_ROWS = 1
    _MAX_VISIBLE_ROWS = 6

    class Submitted(Message):
        def __init__(self, value: str) -> None:
            super().__init__()
            self.value = value

    class SlashChanged(Message):
        def __init__(self, text: str) -> None:
            super().__init__()
            self.text = text

    class SlashNavigate(Message):
        def __init__(self, offset: int) -> None:
            super().__init__()
            self.offset = offset

    class SlashComplete(Message):
        pass

    class SlashAccepted(Message):
        """Enter was pressed with the menu open: use the selected row."""

    class SlashDismissed(Message):
        pass

    class EscapePressed(Message):
        pass

    class PageTurned(Message):
        """Page up or down, which turns the pages of the conversation."""

        def __init__(self, step: int) -> None:
            super().__init__()
            self.step = step

    class ModeStepped(Message):
        """Shift+Tab, which the app turns into the next mode."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(show_line_numbers=False, **kwargs)
        self.images = PastedImages()
        # Asked before Enter sends; true when it was meant for something else.
        self.takes_enter: Callable[[], bool] = lambda: False
        self._texts = PastedTexts()
        self._images_in_order = asyncio.Lock()
        self._images_awaited = 0
        self._send_with_images = False
        self._slash_menu_open = False
        self._sent: list[str] = []
        self._recalled = 0  # index into _sent; its length means the unsent draft
        self._draft = ""
        # One message set aside. ``_comes_back`` puts it in the box again after the next one is sent.
        self._stashed = ""
        self._comes_back = False
        self._put_back = ""  # what the last send brought back, unless it was changed since

    @property
    def message(self) -> str:
        """The text as it is sent, with everything that was pasted."""
        return self._texts.unfold(self.text)

    def set_text(self, text: str) -> None:
        """Replace the text and put the cursor behind it, ready for more typing."""
        self.load_text(text)
        self.move_cursor(self.document.end)

    @property
    def has_stash(self) -> bool:
        return bool(self._stashed)

    def stash(self, *, comes_back: bool) -> None:
        """Set the message aside, in the place of one that was before."""
        self._stashed, self._comes_back = self.text, comes_back
        self.load_text("")  # and nothing to undo: the message would be there twice

    def unstash(self) -> None:
        text, self._stashed = self._stashed, ""
        self.set_text(text)

    def action_stash(self) -> None:
        if self.text.strip():
            self.stash(comes_back=True)
        elif self._stashed:
            self.unstash()

    def action_undo(self) -> None:
        if self._stashed and not self.text:
            self.unstash()
        else:
            super().action_undo()

    def give_back(self, value: str) -> None:
        """A message that could not be sent. What has been typed since then stays."""
        if self.text.strip() and self.text == self._put_back:
            self.stash(comes_back=True)
        if not self.text.strip():
            self.set_text(value)

    def remember(self, text: str) -> None:
        """Keep ``text`` for recall with the up key."""
        if text and (not self._sent or self._sent[-1] != text):
            self._sent.append(text)
        self._recalled = len(self._sent)

    def set_history(self, texts: list[str]) -> None:
        self._sent = []
        for text in texts:
            self.remember(text)
        self._recalled = len(self._sent)

    def _recall(self, offset: int) -> bool:
        """Show the message before or after the one shown. False when there is none."""
        target = self._recalled + offset
        if not 0 <= target <= len(self._sent):
            return False
        if self._recalled == len(self._sent):
            self._draft = self.text
        self._recalled = target
        self.set_text(self._draft if target == len(self._sent) else self._sent[target])
        return True

    def _leaves_text(self, key: str) -> bool:
        """Whether the key would move the cursor past the first or last visible row."""
        row = self.wrapped_document.location_to_offset(self.cursor_location).y
        return row == 0 if key == "up" else row >= self.wrapped_document.height - 1

    def set_slash_menu_open(self, value: bool) -> None:
        self._slash_menu_open = value

    async def _on_paste(self, event: Paste) -> None:
        paths = dropped_images(event.text)
        folded = self._texts.fold(event.text)
        if event.text and not paths and folded == event.text:
            return  # text, which TextArea inserts
        event.prevent_default()
        event.stop()
        if paths:
            self._insert_images(lambda: self.images.drop(paths), event.text)
        elif folded:
            self.move_cursor(self.replace(folded, *self.selection).end_location)
        else:  # what some terminals send for a clipboard without text
            self.action_paste()

    def action_paste(self) -> None:
        """Paste the image on the clipboard, or else the text that was copied in this window."""
        self._insert_images(self.images.paste, self._texts.fold(self.app.clipboard))

    def action_delete_left(self) -> None:
        """Backspace takes the marker of something pasted as a whole."""
        row, column = self.cursor_location
        length = marker_length(self.document.get_line(row)[:column]) if self.selection.is_empty else 0
        if length:
            self.delete((row, column - length), (row, column))
        else:
            super().action_delete_left()

    def _insert_images(self, read: Callable[[], str], otherwise: str) -> None:
        async def insert() -> None:
            problem = ""
            try:
                async with self._images_in_order:
                    text = await asyncio.to_thread(read)
                if not text and not otherwise:
                    problem = t("tui.paste.no_image")
            except (ValueError, OSError) as exc:
                text, problem = "", t("tui.paste.unusable", reason=error_text(exc))
            text = f"{text} " if text else otherwise
            if text:
                self.move_cursor(self.replace(text, *self.selection).end_location)
            if problem:
                self._send_with_images = False
                self.notify(problem, severity="warning", markup=False)
            self._images_awaited -= 1
            if self._send_with_images and not self._images_awaited:
                self._send_with_images = False
                self.submit_text()

        self._images_awaited += 1
        self.run_worker(insert(), exit_on_error=False)

    def on_mount(self) -> None:
        self._fit_height()

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        if event.text_area is self:
            self._fit_height()
            self.post_message(self.SlashChanged(self.text))

    def _fit_height(self) -> None:
        rows = min(
            self._MAX_VISIBLE_ROWS,
            max(self._MIN_VISIBLE_ROWS, self.wrapped_document.height),
        )
        self.styles.height = rows

    def on_key(self, event: Key) -> None:
        # iTerm2's xterm modifyOtherKeys protocol represents Shift+Enter as
        # ``shift+\\r``; Textual's Kitty protocol calls it ``shift+enter``.
        if event.key in {"shift+enter", "shift+\r", "ctrl+j"}:
            event.prevent_default()
            event.stop()
            start, end = self.selection
            self.replace("\n", start, end, maintain_selection_offset=False)
            return
        if self._slash_menu_open:
            if event.key == "up":
                event.prevent_default()
                event.stop()
                self.post_message(self.SlashNavigate(-1))
                return
            if event.key == "down":
                event.prevent_default()
                event.stop()
                self.post_message(self.SlashNavigate(1))
                return
            if event.key == "tab":
                event.prevent_default()
                event.stop()
                self.post_message(self.SlashComplete())
                return
            if event.key == "enter":
                event.prevent_default()
                event.stop()
                self.post_message(self.SlashAccepted())
                return
            if event.key == "escape":
                event.prevent_default()
                event.stop()
                self.post_message(self.SlashDismissed())
                return
        if event.key in {"escape", "shift+tab"}:
            event.prevent_default()
            event.stop()
            self.post_message(self.EscapePressed() if event.key == "escape" else self.ModeStepped())
            return
        if event.key in {"pageup", "pagedown"}:
            event.prevent_default()
            event.stop()
            self.post_message(self.PageTurned(-1 if event.key == "pageup" else 1))
            return
        if event.key in {"up", "down"} and self._leaves_text(event.key):
            if self._recall(-1 if event.key == "up" else 1):
                event.prevent_default()
                event.stop()
            return
        if event.key != "enter":
            return
        event.prevent_default()
        event.stop()
        self.submit_text()

    def submit_text(self) -> None:
        if self.takes_enter():
            return
        if self._images_awaited:  # they belong to this message
            self._send_with_images = True
            return
        value = self.message.strip()
        if not value:
            return
        self.remember(self.text.strip())
        self.clear()
        self._put_back = ""
        if self._stashed and self._comes_back:
            self._put_back = self._stashed
            self.unstash()
        self.post_message(self.Submitted(value))
