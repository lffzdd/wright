"""The browser an agent drives, as the application layer sees it."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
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


# Whether the page at an address may be read and used in the person's own browser now.
SitePermission = Callable[[str], bool]
UserBrowserFactory = Callable[[SitePermission], BrowserEngine]


@dataclass(frozen=True)
class ExtensionState:
    """Wright's extension in the person's own browsers."""

    folder: str
    # Browsers that know which program the extension talks to.
    browsers: tuple[str, ...] = ()
    # Browsers in which it runs now.
    connected: tuple[str, ...] = ()


class PageFiles(Protocol):
    """Files of the project as pages, served to the browser only."""

    @property
    def port(self) -> int | None: ...

    def find(self, named: str) -> Path | None:
        """The file that ``named`` means, or None when it is an address or there is no such file."""
        ...

    def address(self, page: Path) -> str: ...

    def close(self) -> None: ...


__all__ = [
    "BrowserEngine", "BrowserEngineFactory", "BrowserError", "ExtensionState", "PageFiles", "SitePermission", "UserBrowserFactory",
]
