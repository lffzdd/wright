"""Point tests at a local OpenAI-compatible endpoint through a user provider."""

from __future__ import annotations

import time
from collections.abc import Iterable

from wright.domain.model.llm.providers import ListedModels
from wright.infrastructure.config.provider_store import JsonProviderConfigStore
from wright.infrastructure.persistence.model_list_cache import JsonModelListCache

LOCAL_PROVIDER = "local"


def use_local_provider(
    monkeypatch,
    base_url: str = "http://127.0.0.1:9/v1",
    *,
    key: str = "test-key",
    models: Iterable[str] = (),
    protocol: str = "auto",
) -> str:
    """Add provider ``local`` under the current WRIGHT_HOME; ``models`` route there by bare name."""
    JsonProviderConfigStore().write({
        LOCAL_PROVIDER: {"name": "Local", "base_url": base_url, "protocol": protocol},
    })
    monkeypatch.setenv("LOCAL_API_KEY", key)
    names = tuple(models)
    if names:
        JsonModelListCache().save(LOCAL_PROVIDER, ListedModels(names, time.time()))
    return LOCAL_PROVIDER


__all__ = ["LOCAL_PROVIDER", "use_local_provider"]
