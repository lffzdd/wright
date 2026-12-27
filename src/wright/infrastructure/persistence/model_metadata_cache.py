"""Cached public model metadata under ``~/.wright/cache/models-metadata.json``."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...core.json_file import replace_text
from ...core.paths import wright_home
from ...domain.model.llm.metadata import (
    MetadataSnapshot,
    ModelCapability,
    ModelMetadata,
)
from ...domain.model.llm.model_names import known_efforts
from ...domain.model.llm.pricing import ModelPrice

# Raised when more is read from the catalog: an unchanged one would answer 304 and never fill it in.
_VERSION = 2
_VALID_CAPS: frozenset[str] = frozenset({"vision", "tools", "reasoning"})


class JsonModelMetadataCache:
    def __init__(self, home: Path | None = None) -> None:
        self._home = home

    def _path(self) -> Path:
        return (self._home or wright_home()) / "cache" / "models-metadata.json"

    def load(self) -> MetadataSnapshot | None:
        path = self._path()
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return None
            providers: dict[str, dict[str, ModelMetadata]] = {}
            raw_providers = data.get("providers")
            if isinstance(raw_providers, dict):
                for provider_id, table in raw_providers.items():
                    if not isinstance(table, dict):
                        continue
                    parsed_table = decode_metadata_map(table)
                    if parsed_table:
                        providers[str(provider_id).lower()] = parsed_table
            raw_models = data.get("models")
            models = decode_metadata_map(raw_models) if isinstance(raw_models, dict) else {}
            current = data.get("version") == _VERSION
            return MetadataSnapshot(
                providers=providers,
                models=models,
                fetched_at=float(data.get("fetched_at") or 0.0) if current else 0.0,
                etag=str(data.get("etag") or "") if current else "",
            )
        except (OSError, UnicodeDecodeError, ValueError, TypeError, AttributeError):
            # A cache is only a cache: an unreadable one is the same as none.
            return None

    def save(self, snapshot: MetadataSnapshot) -> None:
        path = self._path()
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": _VERSION,
            "fetched_at": snapshot.fetched_at,
            "etag": snapshot.etag,
            "providers": {
                provider_id: encode_metadata_map(table)
                for provider_id, table in snapshot.providers.items()
                if table
            },
            "models": encode_metadata_map(snapshot.models),
        }
        replace_text(path, json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", mode=0o600)


def encode_metadata_map(items: Mapping[str, ModelMetadata]) -> dict[str, dict[str, Any]]:
    encoded: dict[str, dict[str, Any]] = {}
    for name, item in items.items():
        row = encode_metadata(item)
        if row:
            encoded[str(name)] = row
    return encoded


def decode_metadata_map(raw: Mapping[str, Any]) -> dict[str, ModelMetadata]:
    decoded: dict[str, ModelMetadata] = {}
    for name, row in raw.items():
        if not isinstance(row, Mapping):
            continue
        item = decode_metadata(row)
        if item is not None:
            decoded[str(name)] = item
    return decoded


def encode_metadata(item: ModelMetadata) -> dict[str, Any]:
    row: dict[str, Any] = {}
    if item.context_window and item.context_window > 0:
        row["ctx"] = int(item.context_window)
    if item.price is not None:
        row["price"] = _encode_price(item.price)
    if item.capabilities is not None:
        row["caps"] = list(item.capabilities)
    if item.release_date:
        row["rel"] = item.release_date
    if item.efforts is not None:
        row["eff"] = list(item.efforts)
    if item.default_effort:
        row["eff_default"] = item.default_effort
    return row


def decode_metadata(row: Mapping[str, Any]) -> ModelMetadata | None:
    ctx_raw = row.get("ctx")
    ctx = ctx_raw if isinstance(ctx_raw, int) and not isinstance(ctx_raw, bool) and ctx_raw > 0 else None
    price = _decode_price(row.get("price"))
    caps_raw = row.get("caps")
    caps: tuple[ModelCapability, ...] | None = None
    if isinstance(caps_raw, list):
        caps = tuple(cap for cap in caps_raw if isinstance(cap, str) and cap in _VALID_CAPS)  # type: ignore[misc]
    rel = str(row.get("rel") or "").strip()
    eff_raw = row.get("eff")
    item = ModelMetadata(
        context_window=ctx, price=price, capabilities=caps, release_date=rel,
        efforts=known_efforts(eff_raw) if isinstance(eff_raw, list) else None,
        default_effort=next(iter(known_efforts([row.get("eff_default")])), ""),
    )
    return None if item.is_empty() else item


def _encode_price(price: ModelPrice) -> dict[str, Any]:
    out: dict[str, Any] = {"in": price.input, "out": price.output}
    if price.cache_read is not None:
        out["cache"] = price.cache_read
    if price.long_context_above and price.long_context is not None:
        out["long_above"] = price.long_context_above
        out["long"] = _encode_price(price.long_context)
    return out


def _decode_price(raw: Any) -> ModelPrice | None:
    if not isinstance(raw, Mapping):
        return None
    inp = raw.get("in")
    out = raw.get("out")
    if isinstance(inp, bool) or isinstance(out, bool):
        return None
    if not isinstance(inp, (int, float)) or not isinstance(out, (int, float)) or inp < 0 or out < 0:
        return None
    cache_raw = raw.get("cache")
    cache = (
        float(cache_raw)
        if isinstance(cache_raw, (int, float)) and not isinstance(cache_raw, bool) and cache_raw >= 0
        else None
    )
    long_above_raw = raw.get("long_above")
    long_above = (
        long_above_raw
        if isinstance(long_above_raw, int) and not isinstance(long_above_raw, bool) and long_above_raw > 0
        else None
    )
    long_price = _decode_price(raw.get("long")) if long_above is not None else None
    return ModelPrice(
        input=float(inp),
        output=float(out),
        cache_read=cache,
        long_context_above=long_above if long_price is not None else None,
        long_context=long_price,
    )


__all__ = [
    "JsonModelMetadataCache",
    "decode_metadata",
    "decode_metadata_map",
    "encode_metadata",
    "encode_metadata_map",
]
