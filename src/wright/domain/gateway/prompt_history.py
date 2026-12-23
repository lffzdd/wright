"""What the person typed before in a project, in any session."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class PastPrompt:
    text: str
    sent_at: str = ""  # ISO 8601, UTC


class PromptHistory(Protocol):
    def add(self, text: str) -> None:
        """Keep ``text``. A history that cannot be written never stops a message."""

    def entries(self) -> list[PastPrompt]:
        """Oldest first; a text sent more than once appears where it was sent last."""
