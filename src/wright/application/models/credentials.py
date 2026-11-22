"""Credentials of providers: a key from the environment, or a sign-in."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from ...domain.gateway.credentials import (
    API_KEY,
    NO_CREDENTIAL,
    Credential,
    CredentialError,
    SignIn,
)
from ...domain.model.llm.providers import ProviderSpec


class EnvironmentCredentials:
    """A provider's key wins; a provider that takes a sign-in falls back to it."""

    def __init__(self, environ: Mapping[str, str], sign_ins: Iterable[SignIn] = ()) -> None:
        self._environ = environ
        self._sign_ins = {item.id: item for item in sign_ins}

    def credential(self, provider: ProviderSpec) -> Credential | None:
        if not provider.key_env:
            return Credential(NO_CREDENTIAL)
        if (self._environ.get(provider.key_env) or "").strip():
            return Credential(API_KEY)
        sign_in = self._sign_ins.get(provider.sign_in) if provider.sign_in else None
        if sign_in is not None and sign_in.available():
            return Credential(sign_in.id, protocol=sign_in.protocol, refreshes=True)
        return None

    def secret(self, provider: ProviderSpec, credential: Credential) -> str:
        if credential.kind == NO_CREDENTIAL:
            return ""
        if credential.kind == API_KEY:
            value = (self._environ.get(provider.key_env) or "").strip()
            if not value:
                raise CredentialError(f"Set {provider.key_env} to use {provider.name}")
            return value
        sign_in = self._sign_ins.get(credential.kind)
        if sign_in is None or credential.kind != provider.sign_in:
            raise CredentialError(f"{provider.name} cannot use the {credential.kind} sign-in here")
        return sign_in.token()


__all__ = ["EnvironmentCredentials"]
