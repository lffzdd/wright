"""Set and remove the API keys Wright knows, without returning their full values.

Only named keys may be written, and only into the system keychain or the user's
``~/.wright/.env``. A key set outside them (the shell, or a project ``.env``) wins over it
at startup, so the page shows it as set elsewhere and leaves it alone.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from ...domain.gateway.secrets import SecretPlace, SecretStore
from ...domain.model.llm.providers import ProviderRegistry
from ...domain.model.settings import SettingsError

SecretSource = Literal["keychain", "file", "env", "missing"]
SecretGroup = Literal["models", "search", "knowledge"]

_MAX_LENGTH = 4096
_PREVIEW_PREFIXES = ("sk-ant-", "sk-proj-", "sk-or-", "sk-", "AIza")


@dataclass(frozen=True)
class ManagedSecret:
    name: str
    group: SecretGroup


_OTHER_SECRETS = (
    ManagedSecret("TAVILY_API_KEY", "search"),
    ManagedSecret("BRAVE_API_KEY", "search"),
    ManagedSecret("SILICONFLOW_API_KEY", "knowledge"),
)


def managed_secrets(model_keys: tuple[str, ...] | None = None) -> tuple[ManagedSecret, ...]:
    """Every key the page may write: each provider's, then search and knowledge keys."""
    keys = model_keys if model_keys is not None else ProviderRegistry().key_envs()
    models = tuple(ManagedSecret(name, "models") for name in dict.fromkeys(keys))
    names = {item.name for item in models}
    return (*models, *(item for item in _OTHER_SECRETS if item.name not in names))


class SecretsService:
    def __init__(self, store: SecretStore, *, model_keys: Callable[[], tuple[str, ...]] | None = None) -> None:
        self.store = store
        self._model_keys = model_keys

    def source(self, name: str) -> SecretSource:
        return self._source(name, self.store.stored().get(name))

    def describe(self) -> dict[str, Any]:
        stored = self.store.stored()
        secrets: list[dict[str, Any]] = []
        for item in self._managed():
            value = stored.get(item.name)
            source = self._source(item.name, value)
            row: dict[str, Any] = {"name": item.name, "group": item.group, "source": source}
            if item.group == "models" and source in ("file", "keychain") and value and len(value) >= 24:
                prefix = next((part for part in _PREVIEW_PREFIXES if value.startswith(part)), "")
                row["preview"] = f"{prefix}••••••••{value[-4:]}"
            if source == "keychain" and not value:
                row["unreadable"] = True
            secrets.append(row)
        return {
            "path": str(self.store.path()), "keychain": self.store.keychain(),
            "storage": "keychain" if self.store.keychain() and self.store.prefers_keychain() else "file", "secrets": secrets,
        }

    def move(self, to: SecretPlace) -> dict[str, Any]:
        """Take every key Wright manages to the keychain, or back to the file."""
        failed = self.store.move([item.name for item in self._managed()], to)
        return {**self.describe(), "failed": failed}

    def set(self, name: str, value: str | None) -> dict[str, Any]:
        """Write one key; ``None`` or an empty value removes it."""
        self._check(name)
        text = (value or "").strip()
        if text and (len(text) > _MAX_LENGTH or any(ch in text for ch in "'\"\\") or not text.isprintable()):
            raise SettingsError(f"{name} must be one line of printable text without quotes or backslashes")
        self.store.write(name, text or None)
        return self.describe()

    def _check(self, name: str) -> None:
        if name not in {item.name for item in self._managed()}:
            raise SettingsError(f"{name} is not a key Wright manages")
        if self.source(name) == "env":
            raise SettingsError(f"{name} is set outside Wright, in the environment; change or unset it there")

    def _source(self, name: str, stored: str | None) -> SecretSource:
        live = (self.store.environment().get(name) or "").strip()
        place = self.store.place(name)
        if place and (not live or live == stored):
            return place
        return "env" if live else "missing"

    def _managed(self) -> tuple[ManagedSecret, ...]:
        return managed_secrets(self._model_keys() if self._model_keys is not None else None)


__all__ = ["ManagedSecret", "SecretsService", "managed_secrets"]
