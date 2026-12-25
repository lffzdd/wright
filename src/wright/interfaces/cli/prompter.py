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
from prompt_toolkit.formatted_text import HTML
from prompt_toolkit.input.typeahead import clear_typeahead
from prompt_toolkit.keys import Keys

from ...domain.policy.permission.types import PermissionPrompt
from ..i18n import t
from ..rendering.permission import arrange_choices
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


def _ask(prompt_text: HTML, cancelled: Cancelled, screen: Screen) -> str:
    """Read one line. A request cancelled meanwhile ends it like the end of input."""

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
        return prompt(prompt_text, pre_run=close_when_cancelled).strip()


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
        self._renderer.present_permission(payload)
        prompt_text = HTML(f"  <b><ansiyellow>{t('cli.allow_prompt')} </ansiyellow></b>")
        once = any(choice["id"] == "allow_once" for choice in choices)
        unclear = "cli.allow_unclear" if once else "cli.allow_unclear_no_once"
        hidden = bool(more)
        try:
            _discard_typed_text(cancelled)
            while True:
                answer = _ask(prompt_text, cancelled, self._renderer.screen)
                if hidden and answer == str(len(main) + 1):
                    hidden = False
                    self._renderer.show_more_answers(payload)
                    continue
                choice = _chosen(answer, main if hidden else choices)
                if choice is not None:
                    return choice
                if not is_terminal():
                    return "deny"  # nobody there to ask again
                count = len(main) + 1 if hidden else len(choices)
                self._renderer.show_line(t(unclear, count=count), style="yellow")
        except (EOFError, KeyboardInterrupt):
            return "deny"

    def collect_user(self, payload: dict[str, Any], cancelled: Cancelled = _never) -> str | None:
        options = tuple(payload.get("options") or ())
        self._renderer.present_question(
            question=str(payload.get("question", "")),
            context=str(payload.get("context", "")),
            options=options,
        )
        prompt_text = HTML(f"<b><ansicyan>{t('cli.answer_prompt')} ❯ </ansicyan></b>")
        try:
            _discard_typed_text(cancelled)
            while True:
                answer = _ask(prompt_text, cancelled, self._renderer.screen)
                if answer:
                    return answer
                self._renderer.show_line(t("cli.answer_empty"), style="yellow")
        except (EOFError, KeyboardInterrupt):
            self._renderer.show_blank()
            return None
