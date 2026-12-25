"""Collect permission and ask_user answers with prompt_toolkit.

Display is delegated to ``ConsoleRenderer`` public methods. This class does
not read the renderer's private display state, and it does not route through
an interaction hub. The input controller and ``RoutedPrompter`` do that.
"""

from __future__ import annotations

import asyncio
import sys
import time
from collections.abc import Callable, Iterable
from typing import Any

from prompt_toolkit import prompt
from prompt_toolkit.application import get_app, get_app_session
from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.input.typeahead import clear_typeahead
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.keys import Keys
from rich.console import Console
from rich.text import Text

from ...domain.policy.permission.types import PermissionPrompt
from ..i18n import t
from ..rendering.permission import answer_text, arrange_choices, choice_detail
from .console_renderer import ConsoleRenderer
from .screen import Screen

# A request may appear while the person is typing. Keys count as an answer only
# after this long without one, as in the TUI.
_TYPING_PAUSE = 0.5

Cancelled = Callable[[], bool]


def _never() -> bool:
    return False


def _discard_typed_text(cancelled: Cancelled) -> None:
    """Drop what was typed before the request was on screen, and the rest of that sentence."""
    source = get_app_session().input
    clear_typeahead(source)
    # Only a person pauses; from a pipe, drop what has arrived so far.
    pause = _TYPING_PAUSE if is_terminal() else 0.0
    with source.raw_mode():
        last_key = time.monotonic()
        while not cancelled():
            keys = [press.key for press in (*source.read_keys(), *source.flush_keys())]
            if Keys.ControlC in keys:
                raise KeyboardInterrupt
            if keys:
                last_key = time.monotonic()
            elif time.monotonic() - last_key >= pause:
                return
            else:
                time.sleep(0.02)


def is_terminal() -> bool:
    return sys.stdin is not None and sys.stdin.isatty()


class _Menu:
    """Answers above the line for typing: the arrows move through them, and a number typed there does too."""

    def __init__(self, rows: list[tuple[str, str]], *, hint: str, index: int = 0) -> None:
        self.rows = rows
        self.hint = hint
        self.index = index

    @property
    def current(self) -> int:
        typed = get_app().current_buffer.text.strip()
        return int(typed) - 1 if typed.isdecimal() and 1 <= int(typed) <= len(self.rows) else self.index

    def keys(self) -> KeyBindings:
        bindings = KeyBindings()

        def move(event: Any, step: int) -> None:
            self.index = (self.current + step) % len(self.rows)
            event.current_buffer.reset()

        bindings.add("up")(lambda event: move(event, -1))
        bindings.add("down")(lambda event: move(event, 1))
        return bindings

    def draw(self, label: StyleAndTextTuples) -> StyleAndTextTuples:
        current, width = self.current, get_app().output.get_size().columns
        shown: StyleAndTextTuples = []
        for index, (answer, detail) in enumerate(self.rows):
            chosen = index == current
            for line, text in enumerate(_wrapped(f"{index + 1}. {answer}", width - 5)):
                mark = "❯ " if chosen and not line else "  "
                shown.append(("bold ansicyan" if chosen else "", f"  {mark}{text}\n"))
            if chosen and detail:
                shown += [("dim", f"       {text}\n") for text in _wrapped(detail, width - 8)]
        return [*shown, ("dim", f"  {self.hint}\n"), *label]


def _wrapped(text: str, width: int) -> list[str]:
    width = max(10, width)
    return [line.plain.rstrip() for line in Text(text).wrap(Console(width=width), width)]


def _ask(label: StyleAndTextTuples, cancelled: Cancelled, screen: Screen, menu: _Menu | None = None) -> str:
    """Read one line. A request cancelled meanwhile ends it like the end of input.

    With a menu, an empty line is the number of the marked answer, and the menu is gone afterwards.
    """

    def close_when_cancelled() -> None:
        begun()
        app = get_app()

        async def watch() -> None:
            while not cancelled():
                await asyncio.sleep(0.1)
            app.exit(exception=EOFError)

        app.create_background_task(watch())

    if cancelled():
        raise EOFError
    with screen.line() as begun:
        if menu is None:
            return prompt(label, pre_run=close_when_cancelled).strip()

        def begin_menu() -> None:
            get_app().erase_when_done = True
            close_when_cancelled()

        answer = prompt(lambda: menu.draw(label), key_bindings=menu.keys(), pre_run=begin_menu).strip()
        return answer or str(menu.index + 1)


def _chosen(answer: str, choices: Iterable[dict[str, Any]]) -> str | None:
    """The choice an answer names, or None when it names none."""
    ids = [str(choice["id"]) for choice in choices]
    answer = answer.lower()
    if answer == "n":
        return "deny"
    if answer == "y":
        answer = "allow_once"
    elif answer.isdecimal() and 1 <= int(answer) <= len(ids):
        return ids[int(answer) - 1]
    return answer if answer in ids else None


class ConsolePrompter:
    """Terminal implementation of the application ``UserPrompter`` contract."""

    def __init__(self, renderer: ConsoleRenderer) -> None:
        self._renderer = renderer

    def prompt_permission(self, permission_prompt: PermissionPrompt) -> str:
        return self.collect_permission(permission_prompt.to_dict())

    def prompt_user(
        self,
        question: str,
        context: str = "",
        options: tuple[str, ...] = (),
    ) -> str | None:
        return self.collect_user({
            "question": question,
            "context": context,
            "options": options,
        })

    def collect_permission(self, payload: dict[str, Any], cancelled: Cancelled = _never) -> str:
        """The chosen answer. Anything but a clear one refuses or asks again, never approves."""
        main, more = arrange_choices(payload)
        choices = (*main, *more)
        person = is_terminal()
        self._renderer.present_permission(payload, answers=not person)
        label: StyleAndTextTuples = [("bold ansiyellow", f"  {t('cli.allow_prompt')} ")]
        cwd = str(payload.get("cwd") or "")
        rows = [(answer_text(choice, cwd), choice_detail(choice)) for choice in choices]
        start = 0
        once = any(choice["id"] == "allow_once" for choice in choices)
        unclear = "cli.allow_unclear" if once else "cli.allow_unclear_no_once"
        hidden = bool(more)
        try:
            _discard_typed_text(cancelled)
            while True:
                shown = [*rows[:len(main)], (t("terminal.answer.more"), "")] if hidden else rows
                menu = _Menu(shown, hint=t("cli.allow_hint"), index=start) if person else None
                answer = _ask(label, cancelled, self._renderer.screen, menu)
                if hidden and answer == str(len(main) + 1):
                    hidden, start = False, len(main)
                    if not person:
                        self._renderer.show_more_answers(payload)
                    continue
                choice = _chosen(answer, main if hidden else choices)
                if choice is not None:
                    if person:
                        said = next((row[0] for row, offered in zip(rows, choices, strict=True) if offered["id"] == choice),
                                    t("permission.choice.deny"))
                        self._renderer.show_line(f"  {t('cli.allow_prompt')} {said}", style="dim")
                    return choice
                if not person:
                    return "deny"  # nobody there to ask again
                count = len(main) + 1 if hidden else len(choices)
                self._renderer.show_line(t(unclear, count=count), style="yellow")
        except (EOFError, KeyboardInterrupt):
            return "deny"

    def collect_user(self, payload: dict[str, Any], cancelled: Cancelled = _never) -> str | None:
        options = tuple(payload.get("options") or ())
        person = is_terminal() and bool(options)
        self._renderer.present_question(
            question=str(payload.get("question", "")),
            context=str(payload.get("context", "")),
            options=() if person else options,
        )
        label: StyleAndTextTuples = [("bold ansicyan", f"{t('cli.answer_prompt')} ❯ ")]
        menu = _Menu([(str(option), "") for option in options], hint=t("cli.answer_hint")) if person else None
        try:
            _discard_typed_text(cancelled)
            while True:
                answer = _ask(label, cancelled, self._renderer.screen, menu)
                if answer.isdecimal() and answer not in options and 1 <= int(answer) <= len(options):
                    answer = str(options[int(answer) - 1])
                if answer:
                    if person:
                        self._renderer.show_line(f"{t('cli.answer_prompt')} ❯ {answer}", style="dim")
                    return answer
                self._renderer.show_line(t("cli.answer_empty"), style="yellow")
        except (EOFError, KeyboardInterrupt):
            self._renderer.show_blank()
            return None
