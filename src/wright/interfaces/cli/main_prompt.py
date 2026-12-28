"""The line the person types on, with the project's earlier messages and their own editor."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable, Iterable
from pathlib import Path

from prompt_toolkit import PromptSession
from prompt_toolkit.application import get_app, run_in_terminal
from prompt_toolkit.completion import Completer
from prompt_toolkit.filters import Condition, is_searching
from prompt_toolkit.history import History
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.keys import Keys
from prompt_toolkit.styles import Style

from ...application.composition.terminal_input import edit_text
from ...domain.gateway.prompt_history import PromptHistory
from ...domain.gateway.runtime_types import EditorUnavailable
from ..dictation import Dictation
from ..i18n import error_text, t
from ..pasted_images import PastedImages, dropped_images
from ..pasted_text import PastedTexts, marker_length
from .completion import offers

_LEAVING = {"/exit", "/quit"}
# The menu in the terminal's own colors, light or dark.
_MENU = Style.from_dict({
    "completion-menu": "noinherit", "completion-menu.completion": "noinherit",
    "completion-menu.completion.current": "noinherit ansicyan bold",
    "completion-menu.meta.completion": "noinherit ansibrightblack",
    "completion-menu.meta.completion.current": "noinherit ansicyan",
    "bottom-toolbar": "noreverse ansibrightblack",
    "scrollbar.background": "noinherit", "scrollbar.button": "noinherit bg:ansibrightblack",
})


class _PastPrompts(History):
    """What up and ctrl+r go through, also in the next session."""

    def __init__(self, prompts: PromptHistory, texts: PastedTexts) -> None:
        super().__init__()
        self._prompts = prompts
        self._texts = texts

    def load_history_strings(self) -> Iterable[str]:
        return [prompt.text for prompt in reversed(self._prompts.entries())]

    def store_string(self, string: str) -> None:
        if string.strip() not in _LEAVING:
            self._prompts.add(self._texts.unfold(string))


def _marker_at_cursor() -> int:
    buffer = get_app().current_buffer
    return 0 if buffer.selection_state else marker_length(buffer.document.current_line_before_cursor)


def terminal_dictation(
    session: Callable[[], PromptSession[str] | None], place: Callable[[], tuple[Path | None, Path | None]],
) -> Dictation:
    """Talking into the line that is being typed. What it is doing stands below that line."""
    def show(line: str | None) -> None:
        open_line = session()
        if open_line is not None:
            open_line.bottom_toolbar = line
            open_line.app.invalidate()

    def problem(text: str) -> None:
        run_in_terminal(lambda: print(text))

    return Dictation(place, show=show, insert=lambda text: get_app().current_buffer.insert_text(text), problem=problem)


def main_prompt(
    prompts: PromptHistory | None, images: PastedImages | None = None, texts: PastedTexts | None = None,
    step_mode: Callable[[], None] | None = None, completer: Completer | None = None,
    dictation: Dictation | None = None,
) -> PromptSession[str]:
    keys = KeyBindings()
    pasted = images if images is not None else PastedImages()
    pasted_texts = texts if texts is not None else PastedTexts()
    images_in_order = threading.Lock()  # every prompt has an event loop of its own
    awaited: list[KeyPressEvent] = []
    sending = False

    async def insert(event: KeyPressEvent, read: Callable[[], str], otherwise: str) -> None:
        """Put the markers of images into the line, or ``otherwise`` when there are none."""
        nonlocal sending
        problem = ""

        def read_in_order() -> str:
            with images_in_order:
                return read()

        try:
            text = await asyncio.get_running_loop().run_in_executor(None, read_in_order)
            if not text and not otherwise:
                problem = t("tui.paste.no_image")
        except (ValueError, OSError) as exc:
            text, problem = "", t("tui.paste.unusable", reason=error_text(exc))
        awaited.remove(event)
        send, sending = sending and not awaited, sending and bool(awaited)
        event.current_buffer.insert_text(f"{text} " if text else otherwise)
        if problem:
            sending = False
            await run_in_terminal(lambda: print(problem))
        elif send:
            event.current_buffer.validate_and_handle()
        event.app.invalidate()

    def start(event: KeyPressEvent, read: Callable[[], str], otherwise: str = "") -> None:
        def left(_task: asyncio.Task[None]) -> None:
            """The line may be left before the image is there, even before the task has begun."""
            nonlocal sending
            if event in awaited:
                awaited.remove(event)
                sending = False

        awaited.append(event)  # before the next key, which may be enter
        event.app.create_background_task(insert(event, read, otherwise)).add_done_callback(left)

    @keys.add("enter", filter=Condition(lambda: bool(awaited)) & ~is_searching)
    def _send_with_images(_event: KeyPressEvent) -> None:
        nonlocal sending
        sending = True  # the images on their way belong to this message

    @keys.add("c-v", filter=~is_searching)
    @keys.add("escape", "v", filter=~is_searching)
    def _paste_image(event: KeyPressEvent) -> None:
        start(event, pasted.paste)

    @keys.add(Keys.BracketedPaste, filter=~is_searching)
    def _paste(event: KeyPressEvent) -> None:
        text = event.data.replace("\r\n", "\n").replace("\r", "\n")
        if not text:  # what some terminals send for a clipboard without text
            start(event, pasted.paste)
        elif paths := dropped_images(text):
            start(event, lambda: pasted.drop(paths), text)
        else:
            event.current_buffer.insert_text(pasted_texts.fold(text))

    @keys.add("backspace", filter=Condition(lambda: bool(_marker_at_cursor())) & ~is_searching)
    def _delete_marker(event: KeyPressEvent) -> None:
        event.current_buffer.delete_before_cursor(_marker_at_cursor())

    if dictation is not None:
        talking = Condition(lambda: dictation.active)

        @keys.add("c-@", filter=~is_searching)
        def _dictate(_event: KeyPressEvent) -> None:
            dictation.press()

        @keys.add("enter", filter=talking, eager=True)
        def _end_dictation(_event: KeyPressEvent) -> None:
            dictation.finish()

        @keys.add("escape", filter=talking, eager=True)
        @keys.add("c-c", filter=talking, eager=True)
        def _discard_dictation(_event: KeyPressEvent) -> None:
            dictation.cancel()

    if step_mode is not None:
        @keys.add("s-tab", filter=~is_searching)
        async def _step_mode(_event: KeyPressEvent) -> None:
            await run_in_terminal(step_mode, in_executor=True)

    @keys.add("c-g", filter=~is_searching)
    async def _edit(event: KeyPressEvent) -> None:
        buffer = event.current_buffer

        def edit() -> str | None:
            try:
                return edit_text(pasted_texts.unfold(buffer.text))
            except EditorUnavailable as exc:
                print(t("tui.editor.unavailable", editor=exc))
            except (OSError, UnicodeError) as exc:
                print(exc)
            return None

        edited = await run_in_terminal(edit, in_executor=True)
        if edited is not None:
            buffer.text = edited
            buffer.cursor_position = len(edited)

    # Erased when left: the console prints what was sent, and what Wright was doing goes on above the next line.
    return PromptSession(
        completer=completer, style=_MENU,
        # Room for the menu is made only while one may open.
        complete_while_typing=Condition(lambda: offers(get_app().current_buffer.document.text_before_cursor)),
        history=_PastPrompts(prompts, pasted_texts) if prompts is not None else None, key_bindings=keys, erase_when_done=True,
    )
