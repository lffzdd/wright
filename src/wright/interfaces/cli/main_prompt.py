"""The line the person types on, with the project's earlier messages and their own editor."""

from __future__ import annotations

from collections.abc import Iterable

from prompt_toolkit import PromptSession
from prompt_toolkit.application import run_in_terminal
from prompt_toolkit.filters import is_searching
from prompt_toolkit.history import History
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent

from ...application.composition.terminal_input import edit_text
from ...domain.gateway.prompt_history import PromptHistory
from ...domain.gateway.runtime_types import EditorUnavailable
from ..i18n import t

_LEAVING = {"/exit", "/quit"}


class _PastPrompts(History):
    """What up and ctrl+r go through, also in the next session."""

    def __init__(self, prompts: PromptHistory) -> None:
        super().__init__()
        self._prompts = prompts

    def load_history_strings(self) -> Iterable[str]:
        return [prompt.text for prompt in reversed(self._prompts.entries())]

    def store_string(self, string: str) -> None:
        if string.strip() not in _LEAVING:
            self._prompts.add(string)


def main_prompt(prompts: PromptHistory | None) -> PromptSession[str]:
    keys = KeyBindings()

    @keys.add("c-g", filter=~is_searching)
    async def _edit(event: KeyPressEvent) -> None:
        buffer = event.current_buffer

        def edit() -> str | None:
            try:
                return edit_text(buffer.text)
            except EditorUnavailable as exc:
                print(t("tui.editor.unavailable", editor=exc))
            except (OSError, UnicodeError) as exc:
                print(exc)
            return None

        edited = await run_in_terminal(edit, in_executor=True)
        if edited is not None:
            buffer.text = edited
            buffer.cursor_position = len(edited)

    return PromptSession(history=_PastPrompts(prompts) if prompts is not None else None, key_bindings=keys)
