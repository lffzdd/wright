"""Add, change and remove model providers in the user's provider file.

Only the user's own file is written: a project cannot add a provider, because a
provider decides where a key is sent.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from ...domain.gateway.provider_config import ModelListCache, ProviderConfigStore
from ...domain.model.llm.providers import (
    PROVIDER_TEMPLATES,
    ProviderConfigError,
    ProviderRegistry,
    ProviderSpec,
    check_provider_id,
    default_key_env,
    is_builtin,
    providers_from_config,
)

_EDITABLE = frozenset({"name", "base_url", "protocol", "enabled", "model_protocols", "manual_models"})


class ProviderConfigService:
    def __init__(self, store: ProviderConfigStore, cache: ModelListCache | None = None) -> None:
        self.store = store
        self.cache = cache

    def registry(self) -> ProviderRegistry:
        """Every provider. Raises ProviderConfigError when the file is unusable."""
        return ProviderRegistry(providers_from_config(self.store.read()))

    def add(self, body: Mapping[str, Any]) -> ProviderSpec:
        entries = dict(self.store.read())
        template = _template(body.get("template"))
        name = str(body.get("name") or (template.name if template else "")).strip()
        base_url = body.get("base_url") or (template.base_url if template else None)
        protocol = body.get("protocol") or (template.protocol if template else "auto")
        if body.get("id"):
            provider_id = check_provider_id(body["id"])
        elif template is not None and template.id in entries:
            raise ProviderConfigError(f"provider {template.id} already exists")
        else:
            provider_id = _free_id(template.id if template else _slug(name), entries)
        if is_builtin(provider_id) or provider_id in entries:
            raise ProviderConfigError(f"provider {provider_id} already exists")
        if template is not None:
            key_env = template.key_env
        else:
            key_env = default_key_env(provider_id) if body.get("needs_key", True) else ""
        entry: dict[str, Any] = {
            "name": name or provider_id,
            "base_url": base_url,
            "key_env": key_env,
            "protocol": protocol,
        }
        entries[provider_id] = entry
        registry = ProviderRegistry(providers_from_config(entries))
        self.store.write(entries)
        found = registry.get(provider_id)
        assert found is not None
        return found

    def update(self, provider_id: str, changes: Mapping[str, Any]) -> ProviderSpec:
        entries = dict(self.store.read())
        unknown = set(changes) - _EDITABLE
        if unknown:
            raise ProviderConfigError(f"cannot change {', '.join(sorted(unknown))} of a provider")
        if is_builtin(provider_id):
            if set(changes) - {"base_url", "enabled", "manual_models"}:
                raise ProviderConfigError("a built-in provider only takes an endpoint, an enabled flag and manual model IDs")
            entry = dict(entries.get(provider_id) or {})
        elif provider_id in entries:
            entry = dict(entries[provider_id])
        else:
            raise ProviderConfigError(f"no provider {provider_id}")
        for key, value in changes.items():
            if value is None or value == "" or value == {} or (key == "manual_models" and value == []):
                if is_builtin(provider_id) or key in {"enabled", "protocol", "name", "model_protocols", "manual_models"}:
                    entry.pop(key, None)
                    continue
                raise ProviderConfigError(f"provider {provider_id} needs a {key}")
            entry[key] = value
        if entry:
            entries[provider_id] = entry
        else:
            entries.pop(provider_id, None)
        registry = ProviderRegistry(providers_from_config(entries))
        self.store.write(entries)
        if "base_url" in changes and self.cache is not None:
            self.cache.clear(provider_id)
        found = registry.get(provider_id)
        assert found is not None
        return found

    def remove(self, provider_id: str) -> None:
        """Remove a provider of the user's; a built-in one goes back to its defaults."""
        entries = dict(self.store.read())
        if not is_builtin(provider_id) and provider_id not in entries:
            raise ProviderConfigError(f"no provider {provider_id}")
        entries.pop(provider_id, None)
        self.store.write(entries)
        if self.cache is not None:
            self.cache.clear(provider_id)


def _template(value: object) -> ProviderSpec | None:
    if not value:
        return None
    found = next((item for item in PROVIDER_TEMPLATES if item.id == value), None)
    if found is None:
        raise ProviderConfigError(f"no provider template {value}")
    return found


def _slug(name: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:32].strip("-")
    return text or "custom"


def _free_id(base: str, entries: Mapping[str, Any]) -> str:
    candidate, index = base, 2
    while is_builtin(candidate) or candidate in entries:
        suffix = f"-{index}"
        candidate = base[: 32 - len(suffix)] + suffix
        index += 1
    return check_provider_id(candidate)


__all__ = ["ProviderConfigService"]
