"""The launcher behind the Web console's interactive terminals."""

from __future__ import annotations

from ...infrastructure.runtime.pty_terminal import PtyTerminalLauncher
from ..command.user_terminals import UserTerminals


def user_terminals() -> UserTerminals:
    return UserTerminals(PtyTerminalLauncher())
