"""The two browsers of a conversation: its own, and the one the user works in.

``browser_open`` says which one it means; the other tools work in the one that
was opened last. Neither learns of the other.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .session import BrowserSession, page_origin
from .user_browser import UserBrowser

Size = tuple[int, int]


class Browsers:
    def __init__(self, own: BrowserSession, users: UserBrowser) -> None:
        self._own, self._users = own, users
        self._in_users = False

    @property
    def in_users(self) -> bool:
        """Whether the page in front is in the user's own browser."""
        return self._in_users

    def reaches_freely(self, url: str) -> bool:
        return self._own.reaches_freely(url)

    def users_website(self, url: str) -> bool:
        """Whether a website is open to the agent in the user's browser; raises ``ValueError`` for what is no website."""
        page_origin(url)
        return self._users.permitted(url)

    def website(self) -> str:
        """The address of the page in front when it is not one of this computer."""
        return self._users.front if self._in_users else self._own.website()

    def open(self, url: str, *, users: bool, size: Size | None, cancelled: Callable[[], bool]) -> dict[str, Any]:
        if users:
            answer = self._users.open(url, size=size, cancelled=cancelled)
        else:
            width, height = size or (1280, 800)
            answer = self._own.open(url, width=width, height=height, cancelled=cancelled)
        self._in_users = users
        return answer

    def request(self, operation: str, arguments: dict[str, Any], *, cancelled: Callable[[], bool]) -> dict[str, Any]:
        browser = self._users if self._in_users else self._own
        return browser.request(operation, arguments, cancelled=cancelled)

    def close(self) -> None:
        self._own.close()
        self._users.close()


__all__ = ["Browsers"]
