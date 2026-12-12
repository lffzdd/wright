"""Ports for the user's provider list and the model lists fetched from providers."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol

from ..model.llm.metadata import MetadataFetchResult, MetadataSnapshot
from ..model.llm.providers import ListedModels, ProviderSpec


class ModelListError(Exception):
    """A provider's model list could not be fetched; ``refused`` when it turned the credential down."""

    def __init__(self, message: str, *, refused: bool = False) -> None:
        super().__init__(message)
        self.refused = refused


class ProviderConfigStore(Protocol):
    def path(self) -> Path: ...

    def read(self) -> Mapping[str, Any]:
        """Entries keyed by provider id. Raises ProviderConfigError when unreadable."""
        ...

    def write(self, entries: Mapping[str, Any]) -> None: ...


class ModelLister(Protocol):
    def list_models(self, provider: ProviderSpec, *, api_key: str, protocol: str) -> tuple[str, ...]:
        """Model ids the endpoint offers, a ``ModelNames`` when it also reported
        metadata or context windows. Raises ModelListError."""
        ...


class ModelListCache(Protocol):
    def load(self, provider_id: str) -> ListedModels | None: ...

    def save(self, provider_id: str, listed: ListedModels) -> None: ...

    def clear(self, provider_id: str) -> None: ...


class ModelMetadataFetcher(Protocol):
    def fetch(self, *, etag: str = "") -> MetadataFetchResult:
        """Fetch the latest public model metadata catalog using optional ETag revalidation."""
        ...


class ModelMetadataCache(Protocol):
    def load(self) -> MetadataSnapshot | None: ...

    def save(self, snapshot: MetadataSnapshot) -> None: ...


__all__ = [
    "ModelListCache",
    "ModelListError",
    "ModelLister",
    "ModelMetadataCache",
    "ModelMetadataFetcher",
    "ProviderConfigStore",
]
