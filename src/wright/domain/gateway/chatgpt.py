"""Port for Sign in with ChatGPT. Tokens stay inside the infrastructure adapter."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Protocol

from ..model.chatgpt import ChatGPTStatus


class ChatGPTAuthError(Exception):
    """Sign-in, refresh, or plan-usage failed."""


class ChatGPTAuth(Protocol):
    def status(self) -> ChatGPTStatus: ...

    def sharing_enabled(self) -> bool: ...

    def access_token(self) -> str:
        """A live Bearer token. Refreshes when the stored one is near expiry."""
        ...

    def start_login(self, redirect_uri: str) -> str:
        """Begin PKCE login. Returns the authorize URL for the system browser."""
        ...

    def finish_login(self, params: Mapping[str, str]) -> ChatGPTStatus:
        """Complete a pending login from loopback callback query parameters."""
        ...

    def login_loopback(self, *, timeout: float = 300, on_url: Callable[[str], None] | None = None) -> ChatGPTStatus:
        """Bind 127.0.0.1, open the browser, and wait for the callback.

        ``on_url`` gets each page that is opened, to show it: the browser may not open, or be the wrong one.
        """
        ...

    def logout(self) -> None: ...


__all__ = ["ChatGPTAuth", "ChatGPTAuthError"]
