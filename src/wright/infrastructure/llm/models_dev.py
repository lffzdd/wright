"""Fetch live model metadata (pricing, context windows, capabilities, release dates) from models.dev."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from ...core.lazy_import import lazy_module
from ...domain.model.llm.metadata import (
    MetadataFetchResult,
    MetadataSnapshot,
    ModelCapability,
    ModelMetadata,
)
from ...domain.model.llm.model_names import known_efforts
from ...domain.model.llm.pricing import ModelPrice

# Loaded by the first request sent from here.
httpx = lazy_module("httpx")

MODELS_DEV_URL = "https://models.dev/api.json"
_TIMEOUT = 15.0
_ISO_DATE = re.compile(r"^(\d{4}-\d{2})(?:-(\d{2}))?")

# Map Wright provider ids to models.dev provider ids, highest preference first.
_PROVIDER_SOURCES: dict[str, tuple[str, ...]] = {
    "openai": ("openai",),
    "anthropic": ("anthropic",),
    "google": ("google",),
    "deepseek": ("deepseek",),
    "zhipu": ("zai", "zhipuai"),
    "qwen": ("alibaba", "alibaba-cn"),
    "openrouter": ("openrouter",),
    "moonshot": ("moonshotai", "moonshotai-cn"),
    "siliconflow": ("siliconflow", "siliconflow-cn"),
}

# Native vendors whose models seed the canonical fallback table first (ahead of resellers).
_NATIVE_VENDORS: tuple[str, ...] = (
    "openai",
    "anthropic",
    "google",
    "deepseek",
    "zai",
    "zhipuai",
    "alibaba",
    "moonshotai",
    "xai",
    "mistral",
    "cohere",
    "minimax",
)

# Cloud reseller wrappers that duplicate vendor models under platform-specific ids/pricing.
_AGGREGATORS = frozenset({
    "openrouter",
    "siliconflow",
    "siliconflow-cn",
    "togetherai",
    "fireworks-ai",
    "deepinfra",
    "groq",
    "cerebras",
    "amazon-bedrock",
    "google-vertex",
    "google-vertex-anthropic",
    "azure",
    "cloudflare-workers-ai",
    "vercel",
    "github-models",
    "github-copilot",
})


class ModelsDevFetcher:
    """Read-only HTTP client for the public models.dev metadata catalog.

    Sends no API keys or credentials; uses ETag revalidation so unchanged
    checks return HTTP 304 with no response body.
    """

    def __init__(self, http: httpx.Client | None = None, *, url: str = MODELS_DEV_URL) -> None:
        self._http = http
        self._url = url

    def fetch(self, *, etag: str = "") -> MetadataFetchResult:
        headers = {"Accept": "application/json"}
        if etag:
            headers["If-None-Match"] = etag
        client = self._http or httpx.Client(timeout=_TIMEOUT, follow_redirects=True)
        try:
            response = client.get(self._url, headers=headers, timeout=_TIMEOUT)
        except httpx.HTTPError as exc:
            return MetadataFetchResult("error", error=f"Could not reach models.dev: {exc}")
        finally:
            if self._http is None:
                client.close()
        if response.status_code == 304:
            return MetadataFetchResult("not_modified")
        if response.status_code >= 400:
            return MetadataFetchResult("error", error=f"models.dev returned HTTP {response.status_code}")
        try:
            payload = response.json()
        except json.JSONDecodeError:
            return MetadataFetchResult("error", error="models.dev returned invalid JSON")
        if not isinstance(payload, dict):
            return MetadataFetchResult("error", error="models.dev returned an unexpected payload")
        snapshot = parse_models_dev(payload, etag=(response.headers.get("etag") or "").strip())
        return MetadataFetchResult("updated", snapshot=snapshot)


def parse_models_dev(payload: Mapping[str, Any], *, etag: str = "", fetched_at: float = 0.0) -> MetadataSnapshot:
    """Distill a full models.dev ``api.json`` payload into a compact ``MetadataSnapshot``."""
    providers: dict[str, dict[str, ModelMetadata]] = {}
    for wright_id, sources in _PROVIDER_SOURCES.items():
        merged: dict[str, ModelMetadata] = {}
        # Load lower-preference sources first so higher-preference sources overwrite collisions.
        for source_id in reversed(sources):
            for model_id, item in _provider_models(payload, source_id):
                parsed = _parse_model(item)
                if parsed is not None:
                    merged[model_id] = parsed
        if merged:
            providers[wright_id] = merged

    # Build a canonical fallback index for custom gateways and bare model names.
    canonical: dict[str, ModelMetadata] = {}
    seen_sources: set[str] = set()
    for vendor in _NATIVE_VENDORS:
        seen_sources.add(vendor)
        _index_vendor(payload, vendor, canonical)
    for source_id in sorted(payload):
        if source_id in seen_sources or source_id in _AGGREGATORS:
            continue
        _index_vendor(payload, source_id, canonical)
    return MetadataSnapshot(providers=providers, models=canonical, fetched_at=fetched_at, etag=etag)


def _provider_models(payload: Mapping[str, Any], source_id: str) -> list[tuple[str, Mapping[str, Any]]]:
    section = payload.get(source_id)
    if not isinstance(section, Mapping):
        return []
    models = section.get("models")
    if not isinstance(models, Mapping):
        return []
    rows: list[tuple[str, Mapping[str, Any]]] = []
    for raw_id, item in models.items():
        if not isinstance(item, Mapping):
            continue
        model_id = str(item.get("id") or raw_id).strip().lower()
        if model_id:
            rows.append((model_id, item))
    return rows


def _index_vendor(payload: Mapping[str, Any], source_id: str, target: dict[str, ModelMetadata]) -> None:
    for model_id, item in _provider_models(payload, source_id):
        parsed = _parse_model(item)
        if parsed is None:
            continue
        bare = model_id.rsplit("/", 1)[-1]
        if bare and bare not in target:
            target[bare] = parsed
        canonical_id = str(item.get("canonical_model_id") or "").strip().lower()
        if canonical_id and canonical_id not in target:
            target[canonical_id] = parsed


def _parse_model(item: Mapping[str, Any]) -> ModelMetadata | None:
    context_window = _parse_context(item.get("limit"))
    price = _parse_price(item.get("cost"))
    capabilities = _parse_capabilities(item)
    release_date = _parse_date(item.get("release_date"))
    metadata = ModelMetadata(
        context_window=context_window,
        price=price,
        capabilities=capabilities,
        release_date=release_date,
        efforts=_parse_efforts(item),
    )
    return None if metadata.is_empty() else metadata


def _parse_context(limit: Any) -> int | None:
    if not isinstance(limit, Mapping):
        return None
    ctx = _positive_int(limit.get("context"))
    inp = _positive_int(limit.get("input"))
    if inp and ctx:
        return min(inp, ctx)
    return inp or ctx


def _parse_price(cost: Any) -> ModelPrice | None:
    if not isinstance(cost, Mapping):
        return None
    inp = _non_negative_float(cost.get("input"))
    out = _non_negative_float(cost.get("output"))
    if inp is None or out is None:
        return None
    cache_read = _non_negative_float(cost.get("cache_read"))
    long_above, long_price = _parse_long_context(cost)
    return ModelPrice(
        input=inp,
        output=out,
        cache_read=cache_read,
        long_context_above=long_above,
        long_context=long_price,
    )


def _parse_long_context(cost: Mapping[str, Any]) -> tuple[int | None, ModelPrice | None]:
    tiers = cost.get("tiers")
    if isinstance(tiers, list):
        candidates: list[tuple[int, ModelPrice]] = []
        for entry in tiers:
            if not isinstance(entry, Mapping):
                continue
            tier = entry.get("tier")
            if not isinstance(tier, Mapping) or tier.get("type") != "context":
                continue
            threshold = _positive_int(tier.get("size"))
            inp = _non_negative_float(entry.get("input"))
            out = _non_negative_float(entry.get("output"))
            if threshold is None or inp is None or out is None:
                continue
            cache = _non_negative_float(entry.get("cache_read"))
            candidates.append((threshold, ModelPrice(inp, out, cache)))
        if candidates:
            candidates.sort(key=lambda pair: pair[0])
            return candidates[0]
    over_200k = cost.get("context_over_200k")
    if isinstance(over_200k, Mapping):
        inp = _non_negative_float(over_200k.get("input"))
        out = _non_negative_float(over_200k.get("output"))
        if inp is not None and out is not None:
            cache = _non_negative_float(over_200k.get("cache_read"))
            return 200_000, ModelPrice(inp, out, cache)
    return None, None


def _parse_capabilities(item: Mapping[str, Any]) -> tuple[ModelCapability, ...] | None:
    has_signal = any(key in item for key in ("modalities", "tool_call", "reasoning"))
    if not has_signal:
        return None
    caps: list[ModelCapability] = []
    modalities = item.get("modalities")
    if isinstance(modalities, Mapping):
        inputs = modalities.get("input")
        if isinstance(inputs, list) and "image" in inputs:
            caps.append("vision")
    if item.get("tool_call") is True:
        caps.append("tools")
    if item.get("reasoning") is True:
        caps.append("reasoning")
    return tuple(caps)


def _parse_efforts(item: Mapping[str, Any]) -> tuple[str, ...] | None:
    if item.get("reasoning") is False:
        return ()
    options = item.get("reasoning_options")
    if not isinstance(options, list):
        return None
    # The others ("toggle", "budget_tokens") are switched by fields of each provider's own.
    values = [option.get("values") for option in options if isinstance(option, Mapping) and option.get("type") == "effort"]
    return known_efforts(value for listed in values if isinstance(listed, list) for value in listed)


def _parse_date(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    match = _ISO_DATE.match(value.strip())
    if match is None:
        return ""
    year_month, day = match.group(1), match.group(2)
    return f"{year_month}-{day or '01'}"


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value > 0:
        return value
    return None


def _non_negative_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and value >= 0:
        return float(value)
    return None


__all__ = ["MODELS_DEV_URL", "ModelsDevFetcher", "parse_models_dev"]
