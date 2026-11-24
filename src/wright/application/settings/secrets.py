"""Set and remove the API keys Wright knows, without returning their full values.

Only named keys may be written, and only into the user's ``~/.wright/.env``.
A key set outside that file (the shell, or a project ``.env``) wins over it
at startup, so the page shows it as set elsewhere and leaves it alone.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from ...domain.gateway.secrets import SecretStore
from ...domain.model.llm.providers import ProviderRegistry
from ...domain.model.settings import SettingsError

SecretSource = Literal["file", "env", "missing"]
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
        return _source(self.store.stored().get(name), self.store.environment().get(name))

    def describe(self) -> dict[str, Any]:
        stored = self.store.stored()
        environment = self.store.environment()
        secrets: list[dict[str, str]] = []
        for item in self._managed():
            value = stored.get(item.name)
            source = _source(value, environment.get(item.name))
            row = {"name": item.name, "group": item.group, "source": source}
            if item.group == "models" and source == "file" and value and len(value) >= 24:
                prefix = next((part for part in _PREVIEW_PREFIXES if value.startswith(part)), "")
                row["preview"] = f"{prefix}••••••••{value[-4:]}"
            secrets.append(row)
        return {"path": str(self.store.path()), "secrets": secrets}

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
            raise SettingsError(f"{name} is set outside {self.store.path()}; change or unset it there")

    def _managed(self) -> tuple[ManagedSecret, ...]:
        return managed_secrets(self._model_keys() if self._model_keys is not None else None)


def _source(stored: str | None, environment: str | None) -> SecretSource:
    live = (environment or "").strip()
    if stored and (not live or live == stored):
        return "file"
    return "env" if live else "missing"


__all__ = ["ManagedSecret", "SecretsService", "managed_secrets"]
