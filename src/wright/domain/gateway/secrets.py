"""Where API keys are kept: the system keychain or Wright's own ``.env``, and the process environment."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Literal, Protocol

SecretPlace = Literal["keychain", "file"]


class SecretStore(Protocol):
    """The user's keys plus the live environment.

    Nothing here returns a stored value to a caller outside the store: the
    service only needs to know whether a key is set and where.
    """

    def path(self) -> Path: ...

    def stored(self) -> Mapping[str, str]:
        """Non-empty values of the user's keys, for comparison only."""
        ...

    def environment(self) -> Mapping[str, str]: ...

    def write(self, name: str, value: str | None) -> None:
        """Set one key and the environment; ``None`` removes it."""
        ...

    def place(self, name: str) -> SecretPlace | None:
        """Where a key is, even when it cannot be read there now."""
        ...

    def keychain(self) -> str:
        """Which keychain this system has: ``macos``, ``windows``, ``linux`` or empty."""
        ...

    def prefers_keychain(self) -> bool: ...

    def move(self, names: Iterable[str], to: SecretPlace) -> dict[str, str]:
        """Returns why each key that stays where it was could not go."""
        ...


__all__ = ["SecretPlace", "SecretStore"]
