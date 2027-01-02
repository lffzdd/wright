"""Sign in with ChatGPT use cases for the CLI, the Web console and model routing."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from ...common.errors import coded
from ...domain.gateway.chatgpt import ChatGPTAuth, ChatGPTAuthError
from ...domain.gateway.credentials import CredentialError
from ...domain.model.chatgpt import disconnected
from ...domain.model.llm.providers import SIGN_IN_CHATGPT


class ChatGPTService:
    def __init__(self, auth: ChatGPTAuth) -> None:
        self.auth = auth

    def status(self) -> dict[str, Any]:
        return self.auth.status().as_dict()

    def sharing_enabled(self) -> bool:
        return self.auth.sharing_enabled()

    def access_token(self) -> str:
        return self.auth.access_token()

    def start_login(self, redirect_uri: str) -> str:
        return self.auth.start_login(redirect_uri)

    def finish_login(self, params: Mapping[str, str]) -> dict[str, Any]:
        return self.auth.finish_login(params).as_dict()

    def login_loopback(self, *, timeout: float = 300, on_url: Callable[[str], None] | None = None) -> dict[str, Any]:
        return self.auth.login_loopback(timeout=timeout, on_url=on_url).as_dict()

    def logout(self) -> dict[str, Any]:
        self.auth.logout()
        return disconnected().as_dict()


class ChatGPTSignIn:
    """The ChatGPT sign-in as a provider credential; it only speaks responses."""

    id = SIGN_IN_CHATGPT
    protocol = "responses"

    def __init__(self, service: ChatGPTService) -> None:
        self._service = service

    def available(self) -> bool:
        return self._service.sharing_enabled()

    def token(self) -> str:
        try:
            return self._service.access_token()
        except ChatGPTAuthError as exc:
            raise coded(
                CredentialError(f"{exc}; sign in with ChatGPT again in Settings > Models"),
                "error.sign_in", detail=exc,
            ) from exc


__all__ = ["ChatGPTAuthError", "ChatGPTService", "ChatGPTSignIn"]
