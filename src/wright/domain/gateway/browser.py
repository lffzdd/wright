"""The browser an agent drives, as the application layer sees it."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

from .runtime_protocols import EgressDecider


class BrowserError(Exception):
    """What went wrong with the browser or the page, in words for the model."""


class BrowserEngine(Protocol):
    """One browser with one page in front. Every connection it opens is put to its decider."""

    def request(
        self, operation: str, arguments: dict[str, Any], *, timeout: float, cancelled: Callable[[], bool],
    ) -> dict[str, Any]:
        """Run one operation; raises ``BrowserError``. A page that hangs ends the browser.

        ``front`` in the answer is the address of the page in front afterwards.
        """
        ...

    @property
    def running(self) -> bool: ...

    def close(self) -> None: ...


BrowserEngineFactory = Callable[[EgressDecider], BrowserEngine]

__all__ = ["BrowserEngine", "BrowserEngineFactory", "BrowserError"]
