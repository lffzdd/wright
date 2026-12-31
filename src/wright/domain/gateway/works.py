"""Where works are kept."""

from __future__ import annotations

from typing import Protocol

from ..model.work import Work


class IWorks(Protocol):
    def all(self) -> list[Work]:
        """Every usable work: those that come with Wright first, then the user's by name."""
        ...

    def get(self, work_id: str) -> Work:
        """Read one now; raises ``WorkError``."""
        ...

    def shipped(self, work_id: str) -> Work | None:
        """One that comes with Wright, as it came."""
        ...

    def save(self, work: Work) -> Work:
        """Write it. One that comes with Wright gets a version of the user's own."""
        ...

    def delete(self, work_id: str) -> None:
        """Remove it; one that comes with Wright is as it came again."""
        ...
