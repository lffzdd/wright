"""Pure slash-command completion state for the Textual composer."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from ...application.session.dispatch import (
    SLASH_COMMANDS,
    SlashCommand,
    slash_command_matches,
)
from ..command_names import session_commands
from ..commands import help_text
from ..i18n import t


def tui_slash_commands() -> tuple[SlashCommand, ...]:
    """Commands for the fullscreen host, in the active interface language."""
    return (
        *session_commands(),
        SlashCommand("/language", t("tui.command.language"), "/language [en|zh-CN]"),
        SlashCommand("/clear", t("tui.command.clear"), "/clear"),
    )


def tui_command_catalog() -> tuple[SlashCommand, ...]:
    """Return every command visible in the fullscreen host."""
    return slash_command_matches("/", tui_slash_commands())


def tui_help_text() -> str:
    return f"{help_text(tui_slash_commands())}\n\n{t('tui.help.keys')}"


def _skill_commands(
    skills: Iterable[Mapping[str, Any]], commands: tuple[SlashCommand, ...],
) -> tuple[SlashCommand, ...]:
    """Skills in use as ``/id``. A command of the same name wins, as it does on submit."""
    taken = {*SLASH_COMMANDS, *(command.name for command in commands)}
    return tuple(
        SlashCommand(f"/{skill['id']}", str(skill["description"]), f"/{skill['id']}")
        for skill in skills
        if skill["enabled"] and f"/{skill['id']}" not in taken
    )


@dataclass
class SlashCompletion:
    """Tracks matches and selection without depending on Textual widgets."""

    extra_commands: tuple[SlashCommand, ...] | None = None
    matches: tuple[SlashCommand, ...] = field(default_factory=tuple)
    selected_index: int = 0

    def update(
        self, text: str, skills: Iterable[Mapping[str, Any]] = (), prompts: tuple[SlashCommand, ...] = (),
    ) -> None:
        commands = self.extra_commands if self.extra_commands is not None else tui_slash_commands()
        self.matches = slash_command_matches(text, (*commands, *_skill_commands(skills, commands), *prompts))
        # A command typed in full is the one meant, also when a longer one sorts before it.
        self.selected_index = next(
            (index for index, command in enumerate(self.matches) if command.name == text.lower()), 0,
        )

    def move(self, offset: int) -> None:
        if self.matches:
            self.selected_index = (self.selected_index + offset) % len(self.matches)

    def window(self, size: int = 5) -> list[tuple[bool, SlashCommand]]:
        """The rows that fit the menu, with the selected one always among them."""
        start = max(0, min(self.selected_index - size // 2, len(self.matches) - size))
        return [
            (index == self.selected_index, command)
            for index, command in enumerate(self.matches[start:start + size], start)
        ]

    def accept(self, text: str) -> tuple[str, bool]:
        """What Enter makes of ``text``: the chosen command, and whether it can run as it is."""
        command = self.selected
        if command is None or command.name == text.lower():
            return text, True
        required = [word for word in command.usage.split()[1:2] if not word.startswith("[")]
        return (f"{command.name} ", False) if required else (command.name, True)

    @property
    def selected(self) -> SlashCommand | None:
        if not self.matches:
            return None
        return self.matches[self.selected_index]
