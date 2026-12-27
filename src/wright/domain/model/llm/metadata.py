"""Live model metadata (context windows, pricing, capabilities, release dates) and sorting.

Metadata arrives from multiple layers in strict priority order:

1. User settings overrides (``llm.context_limits``, ``llm.prices``).
2. What the provider's own ``/models`` endpoint reported for the active credential.
3. A cached snapshot of a public model metadata catalog (such as models.dev).
4. Wright's built-in offline fallback tables (``catalog.py``, ``pricing.py``).

All types and sorting rules here are pure domain logic with no I/O.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, TypeVar

from .model_names import name_and_bare, normalize_model_name, snapshot_family
from .pricing import ModelPrice

ModelCapability = Literal["vision", "tools", "reasoning"]

# Trailing date snapshots: -2026-12-11, -20261211, -04-2026.
_DATE_SNAPSHOT = re.compile(r"-(\d{8}|\d{4}-\d{2}-\d{2}|\d{2}-\d{4})$")
# Semantic version token after a separator (e.g. gpt-6.3, deepseek-v4, claude-opus-5-5).
# Trailing "-N" minor segment only matches 1-2 digits so 4-digit years are excluded.
_SEP_VERSION = re.compile(r"(?:^|[-_/:])v?(\d+(?:\.\d+)*(?:-\d{1,2})?)(?=$|[-_/:a-z])")
# Glued version right after a word prefix (e.g. qwen4-max, gpt4o, o3).
_GLUED_VERSION = re.compile(r"[a-z](\d+(?:\.\d+)*)(?=$|[-_/:a-z])")
_PREFIX = re.compile(r"^([a-z]+)")
_VERSION_PAD = 4

T = TypeVar("T")


@dataclass(frozen=True)
class ModelMetadata:
    """Metadata known for one model from one source.

    ``capabilities`` is ``None`` when the source does not report capabilities
    (allowing lower-priority sources to supply them), and ``()`` when the source
    explicitly reports that the model has none of the tracked capabilities.
    """

    context_window: int | None = None
    price: ModelPrice | None = None
    capabilities: tuple[ModelCapability, ...] | None = None
    # ISO date ``YYYY-MM-DD`` when known, empty string otherwise.
    release_date: str = ""
    # Reasoning effort levels it takes; ``None`` when the source does not say, ``()`` when it takes none.
    efforts: tuple[str, ...] | None = None
    # The level it uses when none is asked for, empty when not published.
    default_effort: str = ""

    def is_empty(self) -> bool:
        return (
            self.context_window is None
            and self.price is None
            and self.capabilities is None
            and not self.release_date
            and self.efforts is None
        )


@dataclass(frozen=True)
class MetadataSnapshot:
    """Cached snapshot of a public model metadata catalog."""

    # Lowercase Wright provider id -> lowercase model id -> metadata.
    providers: Mapping[str, Mapping[str, ModelMetadata]] = field(default_factory=dict)
    # Canonical fallback index by lowercase bare or vendor-prefixed model id.
    models: Mapping[str, ModelMetadata] = field(default_factory=dict)
    fetched_at: float = 0.0
    etag: str = ""


@dataclass(frozen=True)
class MetadataFetchResult:
    """Outcome of checking a public model metadata source."""

    status: Literal["updated", "not_modified", "error"]
    snapshot: MetadataSnapshot | None = None
    error: str = ""


def merge_metadata(*layers: ModelMetadata | None) -> ModelMetadata:
    """Combine metadata layers from highest priority to lowest."""
    context_window: int | None = None
    price: ModelPrice | None = None
    capabilities: tuple[ModelCapability, ...] | None = None
    release_date = ""
    efforts: tuple[str, ...] | None = None
    default_effort = ""
    for layer in layers:
        if layer is None:
            continue
        if context_window is None and layer.context_window and layer.context_window > 0:
            context_window = layer.context_window
        if price is None and layer.price is not None:
            price = layer.price
        if capabilities is None and layer.capabilities is not None:
            capabilities = layer.capabilities
        if not release_date and layer.release_date:
            release_date = layer.release_date
        if efforts is None and layer.efforts is not None:
            efforts = layer.efforts
        if not default_effort and layer.default_effort:
            default_effort = layer.default_effort
    return ModelMetadata(
        context_window=context_window,
        price=price,
        capabilities=capabilities,
        release_date=release_date,
        efforts=efforts,
        default_effort=default_effort,
    )


def _match_table(table: Mapping[str, ModelMetadata], candidates: Iterable[str]) -> ModelMetadata | None:
    for candidate in candidates:
        found = table.get(candidate) or table.get(snapshot_family(candidate))
        if found is not None:
            return found
    return None


class MetadataCatalog:
    """Read-only lookup view over a ``MetadataSnapshot``."""

    def __init__(self, snapshot: MetadataSnapshot | None = None) -> None:
        self._snapshot = snapshot

    @property
    def empty(self) -> bool:
        return self._snapshot is None or (not self._snapshot.providers and not self._snapshot.models)

    def served_by(self, provider: str, model: str) -> ModelMetadata | None:
        """What is known of the model at this provider itself."""
        table = self._snapshot.providers.get(provider.strip().lower()) if self._snapshot is not None else None
        return _match_table(table, name_and_bare(normalize_model_name(model))) if table else None

    def lookup(self, model: str, *, provider: str | None = None) -> ModelMetadata | None:
        if self._snapshot is None:
            return None
        key = normalize_model_name(model)
        if not key:
            return None
        candidates = name_and_bare(key)
        if provider:
            found = self.served_by(provider, model)
            if found is not None:
                return found
        # A gateway-qualified name like "openai/gpt-6.3-astra" can match its vendor table.
        head, sep, rest = key.partition("/")
        if sep and rest:
            table = self._snapshot.providers.get(head)
            if table:
                found = _match_table(table, (rest, snapshot_family(rest)))
                if found is not None:
                    return found
        return _match_table(self._snapshot.models, candidates)


def model_version(name: str) -> tuple[int, ...]:
    """Extract a comparable semantic version tuple from a model name."""
    bare = normalize_model_name(name).rsplit("/", 1)[-1]
    cleaned = _DATE_SNAPSHOT.sub("", bare)
    match = _SEP_VERSION.search(cleaned) or _GLUED_VERSION.search(cleaned)
    if match is None:
        return ()
    parts = re.split(r"[.-]", match.group(1))
    return tuple(int(part) for part in parts if part.isdigit())


def _family_prefix(name: str) -> str:
    bare = normalize_model_name(name).rsplit("/", 1)[-1]
    match = _PREFIX.match(bare)
    return match.group(1) if match else ""


def _padded_version(version: tuple[int, ...]) -> tuple[int, ...]:
    if not version:
        return (0,) * _VERSION_PAD
    if len(version) >= _VERSION_PAD:
        return version[:_VERSION_PAD]
    return version + (0,) * (_VERSION_PAD - len(version))


def is_dated_snapshot(name: str) -> bool:
    """Whether ``name`` carries a date snapshot suffix such as ``-2026-12-11``."""
    bare = normalize_model_name(name).rsplit("/", 1)[-1]
    return bool(_DATE_SNAPSHOT.search(bare))


@dataclass(frozen=True)
class SortableModel:
    """Minimal attributes needed to order one provider's models."""

    name: str
    release_date: str = ""
    input_price: float | None = None


def sort_provider_models(items: Sequence[tuple[SortableModel, T]]) -> list[T]:
    """Order one provider's models: newest first, then higher version and flagship tier.

    Models with a known release date come first in descending date order. An
    undated model whose semantic version is strictly higher than the newest dated
    model of the same family prefix (for example a brand-new release not yet in
    the public catalog) sorts right above its family's latest dated model rather
    than falling to the bottom. Ties break by canonical name over dated snapshot,
    higher version, higher input price (flagship over economy), and original order.
    """
    # Track (latest_release_date, max_version) per family prefix among dated models.
    family_latest: dict[str, tuple[str, tuple[int, ...]]] = {}
    for spec, _ in items:
        if not spec.release_date:
            continue
        prefix = _family_prefix(spec.name)
        version = model_version(spec.name)
        if not prefix or not version:
            continue
        prev_date, prev_ver = family_latest.get(prefix, ("", ()))
        family_latest[prefix] = (
            max(prev_date, spec.release_date),
            version if _padded_version(version) > _padded_version(prev_ver) else prev_ver,
        )

    dated: list[tuple[str, int, bool, tuple[int, ...], float, int, T]] = []
    undated: list[tuple[bool, tuple[int, ...], float, int, T]] = []
    for index, (spec, payload) in enumerate(items):
        version = model_version(spec.name)
        padded = _padded_version(version)
        canonical = not is_dated_snapshot(spec.name)
        price = float(spec.input_price) if spec.input_price is not None else -1.0
        eff_date = spec.release_date
        boost = 0
        if not eff_date and version:
            prefix = _family_prefix(spec.name)
            latest = family_latest.get(prefix)
            if latest is not None and padded > _padded_version(latest[1]):
                eff_date = latest[0]
                boost = 1
        if eff_date:
            dated.append((eff_date, boost, canonical, padded, price, -index, payload))
        else:
            undated.append((canonical, padded, price, -index, payload))

    dated.sort(key=lambda row: row[:-1], reverse=True)
    undated.sort(key=lambda row: row[:-1], reverse=True)
    return [row[-1] for row in dated] + [row[-1] for row in undated]


__all__ = [
    "MetadataCatalog",
    "MetadataFetchResult",
    "MetadataSnapshot",
    "ModelCapability",
    "ModelMetadata",
    "SortableModel",
    "is_dated_snapshot",
    "merge_metadata",
    "model_version",
    "sort_provider_models",
]
