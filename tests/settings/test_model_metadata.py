"""Live model metadata fetching, caching, sorting, usable-only filtering and precedence."""

from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest

from wright.application.models import (
    EnvironmentCredentials,
    ModelDirectory,
    ProviderConfigService,
)
from wright.domain.model.llm.catalog import AUTO_CONTEXT_LIMIT
from wright.domain.model.llm.metadata import (
    MetadataCatalog,
    MetadataFetchResult,
    MetadataSnapshot,
    ModelMetadata,
    SortableModel,
    merge_metadata,
    model_version,
    sort_provider_models,
)
from wright.domain.model.llm.pricing import ModelPrice
from wright.domain.model.llm.providers import ModelNames, ProviderSpec
from wright.domain.model.settings import LlmSettings
from wright.infrastructure.config.provider_store import JsonProviderConfigStore
from wright.infrastructure.llm.model_listing import HttpModelLister
from wright.infrastructure.llm.models_dev import ModelsDevFetcher, parse_models_dev
from wright.infrastructure.persistence.model_list_cache import JsonModelListCache
from wright.infrastructure.persistence.model_metadata_cache import (
    JsonModelMetadataCache,
)

_SAMPLE_MODELS_DEV = {
    "openai": {
        "models": {
            "gpt-6.3-astra": {
                "id": "gpt-6.3-astra",
                "release_date": "2026-12-11",
                "tool_call": True,
                "reasoning": True,
                "modalities": {"input": ["text", "image", "pdf", "audio"], "output": ["text"]},
                "limit": {"context": 1_050_000, "input": 922_000, "output": 128_000},
                "cost": {
                    "input": 8,
                    "output": 40,
                    "cache_read": 0.4,
                    "tiers": [
                        {
                            "input": 16,
                            "output": 60,
                            "cache_read": 0.8,
                            "tier": {"type": "context", "size": 272_000},
                        },
                    ],
                },
                "canonical_model_id": "openai/gpt-6.3-astra",
            },
            "gpt-6.2-astra": {
                "id": "gpt-6.2-astra",
                "release_date": "2026-11-17",
                "tool_call": True,
                "reasoning": True,
                "modalities": {"input": ["text", "image"], "output": ["text"]},
                "limit": {"context": 1_050_000, "input": 922_000, "output": 128_000},
                "cost": {"input": 8, "output": 40, "cache_read": 0.4},
            },
            "gpt-6.2-sol": {
                "id": "gpt-6.2-sol",
                "release_date": "2026-11-17",
                "tool_call": True,
                "reasoning": True,
                "modalities": {"input": ["text", "image"], "output": ["text"]},
                "limit": {"context": 1_050_000, "input": 922_000, "output": 128_000},
                "cost": {"input": 2, "output": 10, "cache_read": 0.1},
            },
            "gpt-6.1-terra": {
                "id": "gpt-6.1-terra",
                "release_date": "2026-10-26",
                "tool_call": True,
                "reasoning": True,
                "modalities": {"input": ["text", "image"], "output": ["text"]},
                "limit": {"context": 1_050_000, "input": 922_000, "output": 128_000},
                "cost": {"input": 1, "output": 5, "cache_read": 0.05},
            },
            "gpt-6-luna": {
                "id": "gpt-6-luna",
                "release_date": "2026-09-22",
                "tool_call": True,
                "reasoning": True,
                "modalities": {"input": ["text", "image"], "output": ["text"]},
                "limit": {"context": 1_050_000, "input": 922_000, "output": 128_000},
                "cost": {"input": 0.1, "output": 0.5, "cache_read": 0.01},
            },
        },
    },
    "zai": {
        "models": {
            "glm-5.4": {
                "id": "glm-5.4",
                "release_date": "2026-12-01",
                "tool_call": True,
                "reasoning": True,
                "modalities": {"input": ["text"], "output": ["text"]},
                "limit": {"context": 1_000_000},
                "cost": {"input": 1.5, "output": 4.5, "cache_read": 0.2},
            },
        },
    },
    "alibaba": {
        "models": {
            "qwen4.1-max": {
                "id": "qwen4.1-max",
                "release_date": "2026-12-05",
                "tool_call": True,
                "reasoning": True,
                "modalities": {"input": ["text", "image"], "output": ["text"]},
                "limit": {"context": 1_000_000, "input": 991_808},
                "cost": {"input": 1.4, "output": 4.2, "cache_read": 0.07},
            },
        },
    },
}


class _Clock:
    def __init__(self, now: float = 100_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class _StaticLister:
    def __init__(self, result) -> None:
        self.result = result
        self.calls = 0

    def list_models(self, provider, *, api_key, protocol):
        self.calls += 1
        return self.result


class _RecordingMetadataFetcher:
    def __init__(self, snapshot: MetadataSnapshot | None = None, *, not_modified_etag: str = "") -> None:
        self.snapshot = snapshot
        self.not_modified_etag = not_modified_etag
        self.etags: list[str] = []

    def fetch(self, *, etag: str = "") -> MetadataFetchResult:
        self.etags.append(etag)
        if etag and etag == self.not_modified_etag:
            return MetadataFetchResult("not_modified")
        if self.snapshot is None:
            return MetadataFetchResult("error", error="network unreachable")
        return MetadataFetchResult("updated", snapshot=self.snapshot)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("gpt-6.3-astra", (6, 3)),
        ("gpt-6-luna", (6,)),
        ("gpt-5-2025-08-07", (5,)),
        ("claude-opus-5-5", (5, 5)),
        ("claude-haiku-4-5-20251001", (4, 5)),
        ("qwen4-max", (4,)),
        ("deepseek-v4-pro", (4,)),
        ("o3-pro", (3,)),
        ("aqa", ()),
    ],
)
def test_model_version_extracts_semantic_versions(name, expected):
    assert model_version(name) == expected


def test_sort_provider_models_orders_by_date_then_flagship_and_boosts_only_own_family():
    items = [
        (SortableModel("gpt-5.6-luna", "2026-07-09", 0.2), "gpt-5.6-luna"),
        (SortableModel("gpt-6.2-sol", "2026-11-17", 2.0), "gpt-6.2-sol"),
        (SortableModel("gpt-6.2-astra", "2026-11-17", 8.0), "gpt-6.2-astra"),
        (SortableModel("gpt-6.3-astra", "2026-12-11", 8.0), "gpt-6.3-astra"),
        # Brand-new undated GPT release floats right above dated GPT models.
        (SortableModel("gpt-6.4-astra", "", None), "gpt-6.4-astra"),
        # Dated snapshot sorts behind canonical alias of same date.
        (SortableModel("gpt-6.3-astra-2026-12-11", "2026-12-11", 8.0), "gpt-6.3-astra-2026-12-11"),
    ]
    assert sort_provider_models(items) == [
        "gpt-6.4-astra",
        "gpt-6.3-astra",
        "gpt-6.3-astra-2026-12-11",
        "gpt-6.2-astra",
        "gpt-6.2-sol",
        "gpt-5.6-luna",
    ]

    # An undated newer minor version in an older auxiliary family (lyria-3.5 > lyria-3)
    # must NOT jump ahead of newer mainline families (gemini-4-neon).
    google_items = [
        (SortableModel("lyria-3-clip", "2026-03-01", 0.5), "lyria-3-clip"),
        (SortableModel("lyria-3.5", "", None), "lyria-3.5"),
        (SortableModel("gemini-4-neon", "2026-11-18", 3.0), "gemini-4-neon"),
        (SortableModel("gemini-4-carbon", "2026-11-10", 4.0), "gemini-4-carbon"),
    ]
    assert sort_provider_models(google_items) == [
        "gemini-4-neon",
        "gemini-4-carbon",
        "lyria-3.5",
        "lyria-3-clip",
    ]


def test_parse_models_dev_maps_providers_limits_pricing_and_capabilities():
    snapshot = parse_models_dev(_SAMPLE_MODELS_DEV, etag='W/"v1"', fetched_at=10.0)
    catalog = MetadataCatalog(snapshot)

    gpt63 = catalog.lookup("gpt-6.3-astra", provider="openai")
    assert gpt63 is not None
    assert gpt63.context_window == 922_000
    assert gpt63.capabilities == ("vision", "tools", "reasoning")
    assert gpt63.release_date == "2026-12-11"
    assert gpt63.price is not None
    assert (gpt63.price.input, gpt63.price.output, gpt63.price.cache_read) == (8.0, 40.0, 0.4)
    assert gpt63.price.long_context_above == 272_000
    assert gpt63.price.long_context == ModelPrice(16.0, 60.0, 0.8)

    # Provider aliases: zai -> zhipu, alibaba -> qwen.
    assert catalog.lookup("glm-5.4", provider="zhipu").context_window == 1_000_000
    assert catalog.lookup("qwen4.1-max", provider="qwen").context_window == 991_808
    # Custom gateway referencing a vendor-prefixed or bare canonical model still resolves.
    assert catalog.lookup("openai/gpt-6.3-astra", provider="company-gw").price.input == 8.0
    assert catalog.lookup("gpt-6.3-astra-2026-12-11", provider="openai").price.output == 40.0


def test_models_dev_fetcher_supports_etag_304_and_never_sends_auth():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.headers.get("if-none-match") == 'W/"abc"':
            return httpx.Response(304)
        return httpx.Response(200, headers={"ETag": 'W/"abc"'}, json=_SAMPLE_MODELS_DEV)

    fetcher = ModelsDevFetcher(httpx.Client(transport=httpx.MockTransport(handler)))
    first = fetcher.fetch()
    assert first.status == "updated" and first.snapshot is not None
    assert first.snapshot.etag == 'W/"abc"'
    assert "authorization" not in seen[0].headers

    second = fetcher.fetch(etag='W/"abc"')
    assert second.status == "not_modified"
    assert seen[1].headers["if-none-match"] == 'W/"abc"'


def test_json_model_metadata_cache_round_trips_and_tolerates_corruption(tmp_path):
    cache = JsonModelMetadataCache(tmp_path)
    assert cache.load() is None
    snapshot = parse_models_dev(_SAMPLE_MODELS_DEV, etag='W/"1"', fetched_at=1234.5)
    cache.save(snapshot)
    loaded = cache.load()
    assert loaded is not None
    assert loaded.etag == 'W/"1"' and loaded.fetched_at == 1234.5
    gpt63 = MetadataCatalog(loaded).lookup("gpt-6.3-astra", provider="openai")
    assert gpt63 is not None and gpt63.price.long_context_above == 272_000

    (tmp_path / "cache" / "models-metadata.json").write_text("{corrupt", encoding="utf-8")
    assert cache.load() is None


def test_http_lister_extracts_dates_openrouter_pricing_capabilities_and_preserves_order():
    created_ts = int(datetime(2026, 12, 11, tzinfo=timezone.utc).timestamp())

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "data": [
                {
                    "id": "vendor/newest",
                    "created": created_ts,
                    "top_provider": {"context_length": 400_000},
                    "pricing": {"prompt": "0.000003", "completion": "0.000015", "input_cache_read": "0.0000003"},
                    "architecture": {"input_modalities": ["text", "image"]},
                    "supported_parameters": ["tools", "reasoning"],
                },
                {
                    "id": "vendor/older",
                    "created_at": "2026-01-15T00:00:00Z",
                    "context_length": 128_000,
                },
            ],
        })

    lister = HttpModelLister(httpx.Client(transport=httpx.MockTransport(handler)))
    listed = lister.list_models(ProviderSpec("or", "OR", "https://or.example/v1", "OR_API_KEY"),
                                api_key="k", protocol="chat")
    assert listed == ("vendor/newest", "vendor/older")
    newest = listed.metadata["vendor/newest"]
    assert newest.context_window == 400_000
    assert newest.release_date == "2026-12-11"
    assert newest.price == ModelPrice(3.0, 15.0, 0.3)
    assert newest.capabilities == ("vision", "tools", "reasoning")
    older = listed.metadata["vendor/older"]
    assert older.release_date == "2026-01-15"
    assert older.capabilities is None


def test_merge_metadata_respects_none_vs_empty_capabilities():
    reported = ModelMetadata(context_window=272_000, capabilities=None)
    live = ModelMetadata(context_window=922_000, capabilities=(), release_date="2026-12-11")
    fallback = ModelMetadata(context_window=1_050_000, capabilities=("vision", "tools"))
    merged = merge_metadata(reported, live, fallback)
    assert merged.context_window == 272_000
    # Explicitly empty capabilities from live catalog are not overwritten by fallback.
    assert merged.capabilities == ()
    assert merged.release_date == "2026-12-11"


def test_directory_shows_only_usable_live_models_sorted_with_consistent_context_and_price(tmp_path):
    # Reproduces refreshing OpenAI under ChatGPT sign-in: 5 usable models returned with
    # credential-enforced context windows (272K / 500K) and newly released gpt-6.3-astra.
    returned = ModelNames(
        ("gpt-6-luna", "gpt-6.1-terra", "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.3-astra"),
        {
            "gpt-6-luna": 272_000,
            "gpt-6.1-terra": 500_000,
            "gpt-6.2-astra": 272_000,
            "gpt-6.2-sol": 500_000,
            "gpt-6.3-astra": 272_000,
        },
    )
    snapshot = parse_models_dev(_SAMPLE_MODELS_DEV, etag='W/"live"')
    fetcher = _RecordingMetadataFetcher(snapshot, not_modified_etag='W/"live"')
    lister = _StaticLister(returned)
    clock = _Clock(100_000.0)
    list_cache = JsonModelListCache(tmp_path)
    meta_cache = JsonModelMetadataCache(tmp_path)
    providers = ProviderConfigService(JsonProviderConfigStore(tmp_path), list_cache)
    environ = {"OPENAI_API_KEY": "sk-test"}
    directory = ModelDirectory(
        providers,
        EnvironmentCredentials(environ),
        list_cache,
        lister,
        metadata_cache=meta_cache,
        metadata_fetcher=fetcher,
        clock=clock,
    )

    # Reading overview never hits the network.
    directory.overview(LlmSettings(), environ)
    assert fetcher.etags == []

    # Active refresh fetches both the provider list and public metadata once.
    directory.refresh("openai")
    assert fetcher.etags == [""]

    # A second active refresh sends the cached ETag and receives 304 without losing metadata.
    clock.now += 60
    directory.refresh("openai")
    assert fetcher.etags == ["", 'W/"live"']
    assert meta_cache.load().fetched_at == 100_060.0

    # Overview now shows ONLY the 5 usable OpenAI models (no stale gpt-4o / o3-pro),
    # sorted newest + flagship first, with live prices, capabilities and consistent context windows.
    view = directory.overview(LlmSettings(), environ)
    openai_models = [item for item in view["models"] if item["provider"] == "openai"]
    assert [item["name"] for item in openai_models] == [
        "gpt-6.3-astra",
        "gpt-6.2-astra",
        "gpt-6.2-sol",
        "gpt-6.1-terra",
        "gpt-6-luna",
    ]
    assert "gpt-4o" not in {item["name"] for item in openai_models}

    by_name = {item["name"]: item for item in openai_models}
    router = directory.router(LlmSettings())
    for item in openai_models:
        # The page and the router read the same window; a session fills at most the automatic share of it.
        assert item["context_window"] == router.context_window(item["ref"])
        assert router.context_limit(item["ref"]) == min(item["context_window"], AUTO_CONTEXT_LIMIT)
    assert by_name["gpt-6.3-astra"]["context_window"] == 272_000
    assert by_name["gpt-6.2-astra"]["context_window"] == 272_000
    assert by_name["gpt-6.2-sol"]["context_window"] == 500_000
    assert by_name["gpt-6.3-astra"]["price"] == {"input": 8.0, "output": 40.0, "cache_read": 0.4}
    assert by_name["gpt-6.3-astra"]["capabilities"] == ["vision", "tools", "reasoning"]

    # Default picker promotes newly released gpt-6.3-astra ahead of presets and stays usable-only.
    choices = directory.choices(LlmSettings())
    assert choices == ("openai/gpt-6.3-astra", "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6-luna")
    assert view["role_choices"] == list(choices)

    # Live price_book prices the new model for runtime billing, while llm.prices still wins.
    book = directory.price_book(LlmSettings())
    assert book.price_for("gpt-6.3-astra") is not None
    assert book.price_for("gpt-6.3-astra").input == 8.0
    overridden = directory.price_book(LlmSettings(prices=("gpt-6.3-astra=5/25",)))
    assert overridden.price_for("gpt-6.3-astra").input == 5.0


def test_refresh_stale_fetches_metadata_once_and_respects_zero_refresh_hours(tmp_path):
    snapshot = parse_models_dev(_SAMPLE_MODELS_DEV, etag='W/"v1"')
    fetcher = _RecordingMetadataFetcher(snapshot, not_modified_etag='W/"v1"')
    lister = _StaticLister(ModelNames(("gpt-6.3-astra",)))
    clock = _Clock(100_000.0)
    list_cache = JsonModelListCache(tmp_path)
    meta_cache = JsonModelMetadataCache(tmp_path)
    providers = ProviderConfigService(JsonProviderConfigStore(tmp_path), list_cache)
    environ = {"OPENAI_API_KEY": "k1", "ANTHROPIC_API_KEY": "k2"}
    directory = ModelDirectory(
        providers,
        EnvironmentCredentials(environ),
        list_cache,
        lister,
        metadata_cache=meta_cache,
        metadata_fetcher=fetcher,
        clock=clock,
    )

    # Refreshing two stale providers only fetches models.dev once.
    directory.refresh_stale(LlmSettings(model_list_refresh_hours=24))
    assert lister.calls == 2
    assert len(fetcher.etags) == 1

    # When model_list_refresh_hours is 0, stale refresh fetches nothing.
    clock.now += 100_000
    directory.refresh_stale(LlmSettings(model_list_refresh_hours=0))
    assert lister.calls == 2
    assert len(fetcher.etags) == 1
