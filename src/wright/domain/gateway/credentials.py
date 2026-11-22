"""Ports for a provider's credential: an API key, a sign-in, or none."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ..model.llm.providers import ProviderSpec

API_KEY = "api_key"
NO_CREDENTIAL = "none"
# Any other kind is the id of a sign-in, such as "chatgpt".
CredentialKind = str


class CredentialError(Exception):
    """A credential that exists but cannot be used now, such as an expired sign-in."""


@dataclass(frozen=True)
class Credential:
    """Which credential a request would carry, without its value."""

    kind: CredentialKind
    # The protocol this credential is limited to; None follows the provider.
    protocol: str | None = None
    # The value expires soon after it is issued; fetch it again before each request.
    refreshes: bool = False


class SignIn(Protocol):
    """A sign-in that stands in for a provider's key, such as Sign in with ChatGPT."""

    @property
    def id(self) -> str:
        """Matches ``ProviderSpec.sign_in``."""
        ...

    @property
    def protocol(self) -> str | None: ...

    def available(self) -> bool:
        """Signed in and allowed to be used for requests."""
        ...

    def token(self) -> str:
        """A live bearer token. Raises CredentialError."""
        ...


class CredentialSource(Protocol):
    def credential(self, provider: ProviderSpec) -> Credential | None:
        """Which credential a request would carry, without fetching it; None when missing."""
        ...

    def secret(self, provider: ProviderSpec, credential: Credential) -> str:
        """The value to send as the bearer. Raises CredentialError."""
        ...


__all__ = [
    "API_KEY",
    "NO_CREDENTIAL",
    "Credential",
    "CredentialError",
    "CredentialKind",
    "CredentialSource",
    "SignIn",
]
