"""The slash commands an editor offers, and the answers to those that need no model."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ...application.session.controls import (
    ControlAction,
    apply_control,
    interpret_control,
)
from ...application.session.dispatch import SlashCommand
from ..command_names import session_commands, unknown_session_command
from ..commands import control_text, help_text
from ..i18n import t
from .updates import fenced

# Those the session itself carries out, as a prompt.
_SENT = frozenset({"/compact", "/loop", "/event", "/settings", "/start"})
# The rest of Wright's commands belong to a terminal, or have a control of the editor's own:
# its session list, attachments, stop button and the menus for the mode, the approvals and the model.
_ANSWERED = frozenset({
    "/help", "/status", "/context", "/diff", "/goal", "/tasks", "/effort", "/allow", "/work", "/blocks", "/mcp", "/hooks", "/rename",
})


def editor_commands() -> tuple[SlashCommand, ...]:
    return tuple(command for command in session_commands() if command.name in _SENT | _ANSWERED)


def refusal(text: str, service: Any) -> str:
    """Why ``text`` is a command that does nothing here. Empty for a message, and for a command that works."""
    if unknown := unknown_session_command(text, service):
        return t("cli.command.unknown", command=unknown)
    head = text.split(maxsplit=1)[0].lower() if text.strip() else ""
    if interpret_control(head) is None and head not in {command.name for command in session_commands()}:
        return ""
    return "" if head in _SENT | _ANSWERED else t("acp.command_elsewhere", command=head)


def answer_to(text: str, service: Any) -> Callable[[], str] | None:
    """What answers ``text`` without a turn of the model, or None for everything else."""
    head = text.split(maxsplit=1)[0].lower() if text.strip() else ""
    if head not in _ANSWERED:
        return None
    if head == "/help":
        return lambda: _block(help_text(editor_commands(), own_commands=False))
    action = interpret_control(text)
    return None if action is None else lambda: _control(action, service)


def _control(action: ControlAction, service: Any) -> str:
    result = apply_control(service, action)
    return _block(str(control_text(action, result, service.summary())), "diff" if "patches" in result else "")


def _block(text: str, language: str = "") -> str:
    """Text laid out in columns keeps them only in a code block."""
    return fenced(text, language) if "\n" in text else text


__all__ = ["answer_to", "editor_commands", "refusal"]
