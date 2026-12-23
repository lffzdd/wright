"""Session repository port definition."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class SessionRepository(ABC):
    """Port for persisting and retrieving session states."""

    @abstractmethod
    def save(self, session: Any) -> None:
        """Persist session state."""
        ...

    def save_partial_reply(self, session: Any, text: str) -> None:
        """Keep the reply that is still arriving, so that a killed process does not lose it.

        ``load`` adds it to the session, marked as cut off, if ``save`` has not
        stored that step since. Cheap enough to call every second.
        """
        return None

    @abstractmethod
    def load(self, session_id: str) -> Any | None:
        """Load session state by identifier."""
        ...


# Interface compatibility alias
ISessionRepository = SessionRepository
IStorageGateway = SessionRepository

__all__ = ["ISessionRepository", "IStorageGateway", "SessionRepository"]
