"""How this copy of Wright was installed, and can be replaced."""

from __future__ import annotations

from typing import Protocol


class InstallError(RuntimeError):
    """The installation was not changed, or not as asked."""


class Installer(Protocol):
    def in_app(self) -> bool:
        """Whether this copy is a part of the desktop app, which is replaced as a whole and by itself."""
        ...

    def requirement(self) -> str:
        """What installs the copy that runs now once more; empty when nothing says so."""
        ...

    def command(self, requirement: str) -> list[str]:
        """The command that installs ``requirement`` in place of this copy. Raises ``InstallError`` where there is none."""
        ...

    def install(self, requirement: str) -> str:
        """Install it and return the version the new copy reports. Raises ``InstallError``."""
        ...


__all__ = ["InstallError", "Installer"]
