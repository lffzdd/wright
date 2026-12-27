"""Which reasoning effort levels a model takes, and what goes out when one is chosen."""

from types import SimpleNamespace

import pytest

from wright.application.session.service import effort_view
from wright.domain.model.llm.catalog import ModelRoute, ModelRouter
from wright.domain.model.llm.metadata import (
    MetadataCatalog,
    MetadataSnapshot,
    ModelMetadata,
)
from wright.domain.model.llm.model_names import nearest_effort
from wright.domain.model.llm.providers import ProviderRegistry
from wright.infrastructure.llm.llm import LLMClient
from wright.infrastructure.llm.model_listing import _row_metadata
from wright.infrastructure.llm.models_dev import parse_models_dev
from wright.infrastructure.persistence.model_metadata_cache import (
    JsonModelMetadataCache,
)


@pytest.mark.parametrize(("effort", "levels", "used"), [
    ("high", ("low", "high"), "high"),
    ("medium", ("low", "high"), "low"),
    ("max", ("low", "medium", "high"), "high"),
    ("minimal", ("low", "high"), "low"),
    # Asking for little is not asking for none.
    ("low", ("none", "high"), "high"),
    ("none", ("none", "high"), "none"),
    ("default", ("low",), "default"),
    ("high", (), "default"),
])
def test_a_level_the_model_lacks_becomes_the_next_lower_one(effort, levels, used):
    assert nearest_effort(effort, levels) == used


def test_levels_are_read_from_both_catalogs():
    model = {"id": "m", "reasoning": True, "reasoning_options": [
        {"type": "toggle"}, {"type": "effort", "values": ["max", "low", None, "ultra"]},
    ]}
    payload = {"openai": {"models": {
        "m": model,
        "switch": {"id": "switch", "reasoning": True, "reasoning_options": [{"type": "toggle"}]},
        "plain": {"id": "plain", "reasoning": False},
        "silent": {"id": "silent", "reasoning": True},
    }}}
    found = parse_models_dev(payload).providers["openai"]
    assert {name: item.efforts for name, item in found.items()} == {
        "m": ("low", "max"), "switch": (), "plain": (), "silent": None,
    }
    row = _row_metadata({
        "slug": "m", "default_reasoning_level": "medium",
        "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}, {"effort": "ultra"}],
    })
    assert (row.efforts, row.default_effort) == (("low", "medium"), "medium")


def test_a_cache_written_before_levels_were_read_is_fetched_again(tmp_path):
    cache = JsonModelMetadataCache(tmp_path)
    item = ModelMetadata(efforts=("low", "high"), default_effort="low")
    cache.save(MetadataSnapshot({"openai": {"m": item}}, {}, 9.0, "tag"))
    loaded = cache.load()
    assert (loaded.providers["openai"]["m"], loaded.fetched_at, loaded.etag) == (item, 9.0, "tag")

    path = tmp_path / "cache" / "models-metadata.json"
    path.write_text(path.read_text().replace('"version":2,', ""))
    old = cache.load()
    assert (old.fetched_at, old.etag) == (0.0, "") and old.providers


def _efforts(provider, model, protocol="chat", **known):
    registry = ProviderRegistry()
    return ModelRouter(registry, None, **known).efforts(registry.get(provider), model, protocol)


def test_the_providers_own_list_wins_over_the_public_catalog():
    metadata = MetadataCatalog(MetadataSnapshot({
        "openai": {"m": ModelMetadata(efforts=("low", "max"))},
        "anthropic": {name: ModelMetadata(efforts=("low", "medium", "high")) for name in ("claude-opus-5-6", "claude-opus-5")},
    }))
    listed = {"openai": {"M": ModelMetadata(efforts=("low", "medium"), default_effort="medium")}}
    assert _efforts("openai", "m", metadata=metadata) == (("low", "max"), "")
    assert _efforts("openai", "m", metadata=metadata, listed_metadata=listed) == (("low", "medium"), "medium")
    assert _efforts("anthropic", "claude-opus-5-6", "messages", metadata=metadata)[1] == "medium"
    assert _efforts("anthropic", "claude-opus-5", "messages", metadata=metadata)[1] == "high"
    assert _efforts("openai", "gpt-6-luna") == (("low", "medium", "high"), "")
    assert _efforts("deepseek", "deepseek-v4-pro") == ((), "")


def _client(protocol, efforts):
    route = ModelRoute("m", "m", "p", "https://llm.example/v1", "k", protocol, 1000, efforts=efforts, default_effort="low")
    client = LLMClient.for_route(route, stream=False)
    client.reasoning_effort = "xhigh"
    return client


def test_the_chosen_level_reaches_the_messages_api(monkeypatch):
    client = _client("messages", ("low", "xhigh"))
    sent = []

    def call(_adapter, params, *, stream):
        sent.append(params)
        return iter(())

    monkeypatch.setattr(client._messages_client(), "call", call)
    list(client._call_messages([{"role": "user", "content": "hi"}], None, None, "m", None, effort="xhigh"))
    assert sent[0]["output_config"] == {"effort": "xhigh"}


def test_a_session_shows_the_level_its_model_really_uses():
    client = _client("chat", ("low", "medium"))
    assert effort_view(client, "m") == {
        "reasoning_effort": "medium", "takes_effort": True, "effort_levels": ["low", "medium"], "default_effort": "low",
    }
    assert effort_view(SimpleNamespace(transport_name="messages"), "gpt-6")["takes_effort"] is False
