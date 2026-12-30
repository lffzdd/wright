"""Providers, the model directory and what the settings editor shows about them."""

from __future__ import annotations

import os

import httpx
import pytest

from wright.application.models import (
    EnvironmentCredentials,
    ModelDirectory,
    ProviderConfigService,
)
from wright.domain.gateway.credentials import CredentialError
from wright.domain.gateway.provider_config import ModelListError
from wright.domain.model.llm.providers import ProviderConfigError, ProviderSpec
from wright.domain.model.settings import LlmSettings
from wright.infrastructure.config.provider_store import JsonProviderConfigStore
from wright.infrastructure.llm.model_listing import HttpModelLister
from wright.infrastructure.persistence.model_list_cache import JsonModelListCache


class _Lister:
    def __init__(self, models=(), error: str = "") -> None:
        self.models = tuple(models)
        self.error = error
        self.calls: list[tuple[str, str, str]] = []

    def list_models(self, provider, *, api_key, protocol):
        self.calls.append((provider.id, api_key, protocol))
        if self.error:
            raise ModelListError(self.error)
        return self.models


def _directory(tmp_path, environ=None, lister=None) -> ModelDirectory:
    cache = JsonModelListCache(tmp_path)
    service = ProviderConfigService(JsonProviderConfigStore(tmp_path), cache)
    return ModelDirectory(service, EnvironmentCredentials(environ or {}), cache, lister, clock=lambda: 100.0)


def _by_id(view):
    return {item["id"]: item for item in view["providers"]}


def test_providers_report_whether_their_key_is_set_without_the_key(tmp_path):
    view = _directory(tmp_path, {"ANTHROPIC_API_KEY": "sk-secret", "DEEPSEEK_API_KEY": "  "}).overview(LlmSettings(), {
        "ANTHROPIC_API_KEY": "sk-secret", "DEEPSEEK_API_KEY": "  ",
    })
    providers = _by_id(view)
    assert providers["anthropic"]["key_set"] is True
    assert providers["anthropic"]["status"] == "ready"
    # A blank key counts as unset.
    assert providers["deepseek"]["key_set"] is False
    assert providers["deepseek"]["status"] == "needs_key"
    assert providers["qwen"]["status"] == "needs_base_url"
    assert "sk-secret" not in repr(view)
    assert {item["id"] for item in view["templates"]} >= {"openrouter", "ollama"}


def test_adding_a_provider_from_a_template_then_its_key_makes_it_ready(tmp_path):
    directory = _directory(tmp_path, {"OPENROUTER_API_KEY": "sk-or"})
    added = directory.providers.add({"template": "openrouter"})
    assert (added.id, added.base_url, added.key_env) == ("openrouter", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY")
    view = directory.overview(LlmSettings(), {"OPENROUTER_API_KEY": "sk-or"})
    assert _by_id(view)["openrouter"]["status"] == "ready"
    assert "openrouter" not in {item["id"] for item in view["templates"]}
    with pytest.raises(ProviderConfigError, match="already exists"):
        directory.providers.add({"template": "openrouter"})
    if os.name != "nt":
        assert (tmp_path / "providers.json").stat().st_mode & 0o777 == 0o600


def test_a_custom_provider_gets_its_own_key_name_and_can_be_removed(tmp_path):
    directory = _directory(tmp_path)
    added = directory.providers.add({"name": "Company Gateway", "base_url": "https://gw.example/v1"})
    assert added.id == "company-gateway"
    assert added.key_env == "COMPANY_GATEWAY_API_KEY"
    second = directory.providers.add({"name": "Company Gateway", "base_url": "https://gw2.example/v1"})
    assert second.id == "company-gateway-2"
    local = directory.providers.add({"name": "Local", "base_url": "http://localhost:8000/v1", "needs_key": False})
    assert local.key_env == ""
    directory.providers.update("company-gateway", {"protocol": "messages", "name": "GW"})
    assert directory.registry().get("company-gateway").protocol == "messages"
    directory.providers.remove("company-gateway")
    assert directory.registry().get("company-gateway") is None
    with pytest.raises(ProviderConfigError, match="needs a base_url"):
        directory.providers.update("local", {"base_url": ""})


def test_a_built_in_provider_accepts_endpoint_and_enabled_changes(tmp_path):
    directory = _directory(tmp_path, {"DASHSCOPE_API_KEY": "k"})
    directory.providers.update("qwen", {"base_url": "https://ws.aliyuncs.com/compatible-mode/v1"})
    assert _by_id(directory.overview(LlmSettings(), {"DASHSCOPE_API_KEY": "k"}))["qwen"]["status"] == "ready"
    with pytest.raises(ProviderConfigError, match="built-in"):
        directory.providers.update("qwen", {"name": "Q"})
    directory.providers.update("deepseek", {"enabled": False})
    assert directory.registry().get("deepseek").enabled is False
    # Removing a built-in provider puts it back to its defaults.
    directory.providers.remove("deepseek")
    assert directory.registry().get("deepseek").enabled is True


def test_refresh_lists_models_and_a_failure_keeps_the_old_list(tmp_path):
    lister = _Lister(["gw-model-a", "gw-model-b"])
    directory = _directory(tmp_path, {"GW_API_KEY": "sk-gw"}, lister)
    directory.providers.add({"id": "gw", "name": "GW", "base_url": "https://gw.example/v1"})
    listed = directory.refresh("gw")
    assert listed.models == ("gw-model-a", "gw-model-b") and listed.error == ""
    assert lister.calls == [("gw", "sk-gw", "chat")]
    llm = LlmSettings()
    # Listed models route by their bare name and show in the pickers.
    assert directory.router(llm).route("gw-model-a").provider == "gw"
    assert "gw/gw-model-a" in directory.choices(llm)
    refs = {item["ref"] for item in directory.overview(llm, {})["models"]}
    assert {"gw/gw-model-a", "gw/gw-model-b"} <= refs
    lister.error = "gw refused the key (HTTP 401)"
    failed = directory.refresh("gw")
    assert failed.models == ("gw-model-a", "gw-model-b")
    assert "401" in failed.error
    assert _by_id(directory.overview(llm, {}))["gw"]["listed"]["error"] == failed.error


def test_embedding_and_rerank_models_are_kept_apart_from_chat_models(tmp_path):
    lister = _Lister(["chat-1", "bge-m3-embedding", "bge-reranker-v2"])
    directory = _directory(tmp_path, {"GW_API_KEY": "sk-gw"}, lister)
    directory.providers.add({"id": "gw", "name": "GW", "base_url": "https://gw.example/v1"})
    listed = directory.refresh("gw")
    assert (listed.models, listed.embedding, listed.rerank) == (("chat-1",), ("bge-m3-embedding",), ("bge-reranker-v2",))
    # They survive the cache and are offered only as knowledge-base models.
    view = directory.overview(LlmSettings(), {})
    assert view["embedding_models"] == ["gw/bge-m3-embedding"]
    assert view["rerank_models"] == ["gw/bge-reranker-v2"]
    assert {item["name"] for item in view["models"] if item["provider"] == "gw"} == {"chat-1"}
    assert "gw/bge-m3-embedding" not in directory.choices(LlmSettings())
    # And an explicit provider/model still routes, for the embedding API.
    assert directory.router(LlmSettings()).route("gw/bge-m3-embedding").model == "bge-m3-embedding"


def test_manual_models_are_listed_by_what_they_are_for(tmp_path):
    directory = _directory(tmp_path, {"GW_API_KEY": "sk-gw"}, _Lister(["chat-1", "bge-m3"]))
    directory.providers.add({"id": "gw", "name": "GW", "base_url": "https://gw.example/v1"})
    names = ["my-chat", "Text-Embedding-9", "BGE-M3", "gpt-image-9"]
    directory.update_provider("gw", {"manual_models": names})
    # Before the first list is fetched, too.
    assert directory.overview(LlmSettings(), {})["image_models"] == ["gw/gpt-image-9"]
    directory.refresh("gw")
    view = directory.overview(LlmSettings(), {})
    assert {item["name"] for item in view["models"] if item["provider"] == "gw"} == {"chat-1", "my-chat"}
    assert view["image_models"] == ["gw/gpt-image-9"]
    assert sorted(ref.lower() for ref in view["embedding_models"]) == ["gw/bge-m3", "gw/text-embedding-9"]
    assert "gw/gpt-image-9" not in directory.choices(LlmSettings())


def test_manual_models_survive_refresh_without_overriding_picker_settings(tmp_path):
    directory = _directory(tmp_path, {"ANTHROPIC_API_KEY": "test"}, _Lister(["claude-fetched"]))
    ref = "anthropic/custom-claude"
    directory.update_provider("anthropic", {"manual_models": ["custom-claude", "CUSTOM-CLAUDE"]})
    directory.refresh("anthropic")
    llm = LlmSettings()
    assert directory.router(llm).route(ref).model == "custom-claude"
    assert ref in directory.choices(llm)
    assert ref not in directory.choices(LlmSettings(models=["claude-fetched"]))
    models = directory.overview(llm, {})["models"]
    assert next(model for model in models if model["ref"] == ref)["source"] == "manual"
    disabled = LlmSettings(model=ref, disabled_models=[ref])
    assert "disabled" in directory.overview(disabled, {})["problems"]["llm.model"]
    with pytest.raises(ProviderConfigError, match="invalid manual model ID"):
        directory.update_provider("anthropic", {"manual_models": ["has spaces"]})
    directory.update_provider("anthropic", {"manual_models": []})
    assert ref not in directory.choices(llm)


class _Clock:
    def __init__(self, now: float = 100_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.mark.background_model_lists
def test_stale_lists_are_fetched_again_and_fresh_ones_are_left_alone(tmp_path):
    lister, clock = _Lister(["gw-model"]), _Clock()
    cache = JsonModelListCache(tmp_path)
    service = ProviderConfigService(JsonProviderConfigStore(tmp_path), cache)
    directory = ModelDirectory(service, EnvironmentCredentials({"GW_API_KEY": "k"}), cache, lister, clock=clock)
    service.add({"id": "gw", "name": "GW", "base_url": "https://gw.example/v1"})
    llm = LlmSettings(model_list_refresh_hours=1)
    # Only ready providers: the built-in ones have no key here.
    assert directory.stale(llm) == ("gw",)
    assert set(directory.refresh_stale(llm)) == {"gw"}
    assert directory.stale(llm) == ()
    clock.now += 3601
    assert directory.stale(llm) == ("gw",)
    assert directory.stale(LlmSettings(model_list_refresh_hours=0)) == ()
    thread = directory.refresh_stale_in_background(llm)
    assert thread is not None
    thread.join(5)
    assert directory.stale(llm) == () and len(lister.calls) == 2
    assert directory.refresh_stale_in_background(llm) is None


def test_adding_a_provider_that_is_ready_lists_its_models_at_once(tmp_path):
    lister = _Lister(["llama3"])
    directory = _directory(tmp_path, {}, lister)
    directory.add_provider({"template": "ollama"})
    assert lister.calls == [("ollama", "unused", "chat")]
    assert directory.cache.load("ollama").models == ("llama3",)
    # One that still needs its key waits for it.
    directory.add_provider({"template": "openrouter"})
    assert [call[0] for call in lister.calls] == ["ollama"]
    directory.update_provider("ollama", {"base_url": "http://127.0.0.1:11435/v1"})
    assert len(lister.calls) == 2
    changed = directory.update_provider("ollama", {"model_protocols": {"llama3": "responses"}})
    assert changed.protocol_for("llama3") == "responses" and changed.protocol_for("other") == "chat"
    assert directory.update_provider("ollama", {"model_protocols": {}}).model_protocols == ()


def test_refresh_of_a_provider_without_a_key_says_so_without_fetching(tmp_path):
    lister = _Lister(["x"])
    directory = _directory(tmp_path, {}, lister)
    assert "DEEPSEEK_API_KEY" in directory.refresh("deepseek").error
    assert lister.calls == []


def test_choices_offer_presets_of_ready_providers_and_configured_models_win(tmp_path):
    directory = _directory(tmp_path, {"DEEPSEEK_API_KEY": "k"})
    assert directory.choices(LlmSettings()) == ("deepseek-v4-pro", "deepseek-flash")
    assert directory.choices(LlmSettings(models=("deepseek-flash",))) == ("deepseek-flash",)


def test_an_unreadable_provider_file_is_reported_and_routes_nothing(tmp_path):
    (tmp_path / "providers.json").write_text("{not json", encoding="utf-8")
    directory = _directory(tmp_path, {"ANTHROPIC_API_KEY": "k"})
    view = directory.overview(LlmSettings(), {})
    assert "Could not read" in view["config"]["error"]
    with pytest.raises(ProviderConfigError):
        directory.router(LlmSettings())


def test_models_carry_context_window_and_price_with_user_overrides(tmp_path):
    llm = LlmSettings(prices=("gpt-4o=9/18", "not a price"))
    models = {item["ref"]: item for item in _directory(tmp_path).overview(llm, {})["models"]}
    assert models["gpt-4o"]["provider"] == "openai"
    assert models["gpt-4o"]["context_window"] == 128_000
    assert models["gpt-4o"]["price"] == {"input": 9.0, "output": 18.0, "cache_read": None}
    assert models["claude-opus-5-5"]["preset"] is True


def test_models_that_would_stop_a_session_are_reported_with_the_routing_error(tmp_path):
    directory = _directory(tmp_path, {"ANTHROPIC_API_KEY": "k"})
    problems = directory.overview(LlmSettings(model="claude-opus-5-5", memory_model="gpt-4o"), {})["problems"]
    assert "llm.model" not in problems
    assert "OPENAI_API_KEY" in problems["llm.memory_model"]
    assert "sign in with ChatGPT" in problems["llm.memory_model"]
    assert "No provider serves" in directory.overview(LlmSettings(model="mystery"), {})["problems"]["llm.model"]


def test_http_lister_reads_openai_anthropic_and_chatgpt_shapes():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if "anthropic" in request.url.host:
            if "after_id" not in request.url.params:
                return httpx.Response(200, json={"data": [{"id": "claude-a"}], "has_more": True, "last_id": "claude-a"})
            return httpx.Response(200, json={"data": [{"id": "claude-b"}], "has_more": False})
        if "chatgpt" in request.url.host:
            return httpx.Response(200, json={"models": [{"slug": "gpt-plan"}, {"slug": "hidden", "visibility": "hide"}]})
        if "refuse" in request.url.host:
            return httpx.Response(401, json={})
        return httpx.Response(200, json={"data": [
            {"id": "gpt-x"}, {"id": "text-embedding-3-small"}, {"id": "models/gemini-y"}, {"id": "whisper-1"},
            {"id": "omni-moderation-latest"},
        ]})

    lister = HttpModelLister(httpx.Client(transport=httpx.MockTransport(handler)))
    openai_like = ProviderSpec("p", "P", "https://api.example/v1/", "P_API_KEY")
    assert lister.list_models(openai_like, api_key="k", protocol="chat") == (
        "gpt-x", "text-embedding-3-small", "gemini-y", "whisper-1",
    )
    assert seen[-1].headers["authorization"] == "Bearer k"
    assert str(seen[-1].url) == "https://api.example/v1/models"
    anthropic = ProviderSpec("a", "A", "https://api.anthropic.com/v1/", "A_API_KEY")
    assert lister.list_models(anthropic, api_key="k", protocol="messages") == ("claude-a", "claude-b")
    assert seen[-1].headers["x-api-key"] == "k"
    plan = ProviderSpec("c", "C", "https://chatgpt.example/v1", "C_API_KEY")
    assert lister.list_models(plan, api_key="t", protocol="responses") == ("gpt-plan",)
    with pytest.raises(ModelListError, match="401"):
        lister.list_models(ProviderSpec("r", "R", "https://refuse.example/v1", "R_API_KEY"), api_key="k", protocol="chat")


class _AlwaysSignedIn:
    id = "chatgpt"
    protocol = "responses"

    def available(self) -> bool:
        return True

    def token(self) -> str:
        return "chat-token"


def test_a_non_chat_caller_gets_only_the_providers_own_key(tmp_path):
    directory = _directory(tmp_path, {"SILICONFLOW_API_KEY": "sf-key", "OPENAI_API_KEY": "openai-key"})
    # A key in the environment alone is not enough: the provider decides where it goes.
    with pytest.raises(CredentialError, match="add the siliconflow provider"):
        directory.api_key("siliconflow")

    directory.add_provider({"template": "siliconflow"})
    assert directory.api_key("siliconflow") == "sf-key"

    with pytest.raises(CredentialError, match="SILICONFLOW_API_KEY"):
        _directory(tmp_path, {"OPENAI_API_KEY": "openai-key"}).api_key("siliconflow")

    directory.update_provider("siliconflow", {"enabled": False})
    with pytest.raises(CredentialError, match="switched off"):
        directory.api_key("siliconflow")


def test_a_sign_in_does_not_stand_in_for_a_non_chat_key(tmp_path):
    cache = JsonModelListCache(tmp_path)
    service = ProviderConfigService(JsonProviderConfigStore(tmp_path), cache)
    directory = ModelDirectory(service, EnvironmentCredentials({}, [_AlwaysSignedIn()]), cache)
    assert directory.router(LlmSettings()).state(directory.registry().get("openai")).status == "ready"
    with pytest.raises(CredentialError, match="OPENAI_API_KEY"):
        directory.api_key("openai")


class _Refusing:
    def __init__(self) -> None:
        self.calls = 0

    def list_models(self, provider, *, api_key, protocol):
        self.calls += 1
        raise ModelListError(f"{provider.name} refused the key (HTTP 401)", refused=True)


def test_a_refused_key_is_shown_as_refused_until_another_credential_is_used(tmp_path):
    cache = JsonModelListCache(tmp_path)
    service = ProviderConfigService(JsonProviderConfigStore(tmp_path), cache)
    environ = {"OPENAI_API_KEY": "bad"}
    llm = LlmSettings(model="gpt-4o")

    def directory(env):
        return ModelDirectory(service, EnvironmentCredentials(env, [_AlwaysSignedIn()]), cache, _Refusing())

    directory(environ).refresh("openai")
    view = directory(environ).overview(llm, environ)
    assert _by_id(view)["openai"]["status"] == "key_refused"
    assert "refused" in view["problems"]["llm.model"]

    # Without the key the sign-in is used; the refusal was about the key, not the sign-in.
    view = directory({}).overview(llm, {})
    assert _by_id(view)["openai"]["status"] == "ready"
    assert "llm.model" not in view["problems"]


def test_a_failure_that_is_not_a_refusal_keeps_the_provider_ready(tmp_path):
    directory = _directory(tmp_path, {"OPENAI_API_KEY": "k"}, _Lister(error="OpenAI is down"))
    directory.refresh("openai")
    provider = _by_id(directory.overview(LlmSettings(), {"OPENAI_API_KEY": "k"}))["openai"]
    assert provider["status"] == "ready"
    assert provider["listed"]["error"] == "OpenAI is down"


def test_overview_exposes_catalog_capabilities_without_guessing_unknown_models(tmp_path):
    directory = _directory(tmp_path, {"GW_API_KEY": "k"}, _Lister(["mystery-model", "gpt-4o"]))
    directory.providers.add({"id": "gw", "name": "GW", "base_url": "https://gw.example/v1"})
    directory.refresh("gw")
    models = {item["ref"]: item for item in directory.overview(LlmSettings(), {})["models"]}
    assert models["claude-opus-5-5"]["capabilities"] == ["vision", "tools", "reasoning"]
    assert models["gpt-4o"]["capabilities"] == ["vision", "tools"]
    assert models["deepseek-v4-pro"]["capabilities"] == ["tools", "reasoning"]
    assert models["gw/gpt-4o"]["capabilities"] == ["vision", "tools"]
    assert models["gw/mystery-model"]["capabilities"] == []


def _same_answer_everywhere(directory, llm, environ):
    """The settings view and every picker offer the same models for the same settings."""
    offered = directory.choices(llm)
    assert offered == tuple(directory.overview(llm, environ)["role_choices"])
    return offered


def test_pickers_and_settings_offer_the_same_models(tmp_path):
    environ = {"DEEPSEEK_API_KEY": "k"}
    directory = _directory(tmp_path, environ)
    assert _same_answer_everywhere(directory, LlmSettings(), environ) == ("deepseek-v4-pro", "deepseek-flash")
    # A disabled model is gone from both.
    disabled = LlmSettings(disabled_models=["deepseek/deepseek-flash"])
    assert _same_answer_everywhere(directory, disabled, environ) == ("deepseek-v4-pro",)
    # Configured names nothing can route, or whose provider is not ready, are offered nowhere.
    configured = LlmSettings(models=("deepseek-flash", "my-model", "gpt-4o"))
    assert _same_answer_everywhere(directory, configured, environ) == ("deepseek-flash",)
    # Without any key nothing is offered, configured or not.
    assert _same_answer_everywhere(_directory(tmp_path / "none"), configured, {}) == ()


def test_a_provider_that_refused_its_key_is_offered_nowhere(tmp_path):
    cache = JsonModelListCache(tmp_path)
    service = ProviderConfigService(JsonProviderConfigStore(tmp_path), cache)
    environ = {"OPENAI_API_KEY": "bad"}
    directory = ModelDirectory(service, EnvironmentCredentials(environ), cache, _Refusing())
    directory.refresh("openai")
    llm = LlmSettings(models=("gpt-4o",))
    assert _same_answer_everywhere(directory, llm, environ) == ()


def test_an_unreadable_provider_file_offers_nothing_anywhere(tmp_path):
    (tmp_path / "providers.json").write_text("{not json", encoding="utf-8")
    directory = _directory(tmp_path, {"DEEPSEEK_API_KEY": "k"})
    assert _same_answer_everywhere(directory, LlmSettings(models=("deepseek-flash",)), {}) == ()


def test_lister_keeps_context_windows_the_endpoint_reports():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "generativelanguage.googleapis.com":
            if request.url.path == "/v1beta/models":
                assert request.headers["x-goog-api-key"] == "g"
                if "pageToken" not in request.url.params:
                    return httpx.Response(200, json={
                        "models": [{"name": "models/gemini-a", "inputTokenLimit": 1_048_576}],
                        "nextPageToken": "next",
                    })
                return httpx.Response(200, json={"models": [{"name": "models/gemini-b", "inputTokenLimit": 32_768}]})
            return httpx.Response(200, json={"data": [{"id": "models/gemini-a"}, {"id": "models/gemini-b"}]})
        return httpx.Response(200, json={"data": [
            {"id": "vendor/chat-x", "context_length": 200_000}, {"id": "chat-y"},
        ]})

    lister = HttpModelLister(httpx.Client(transport=httpx.MockTransport(handler)))
    router_like = lister.list_models(ProviderSpec("r", "R", "https://router.example/v1", "R_API_KEY"),
                                     api_key="k", protocol="chat")
    assert router_like == ("vendor/chat-x", "chat-y")
    assert router_like.context_windows == {"vendor/chat-x": 200_000}
    google = lister.list_models(
        ProviderSpec("google", "Google", "https://generativelanguage.googleapis.com/v1beta/openai/", "G"),
        api_key="g", protocol="chat",
    )
    assert google.context_windows == {"gemini-a": 1_048_576, "gemini-b": 32_768}


def test_a_reported_context_window_is_cached_and_used_when_the_table_has_none(tmp_path):
    from wright.domain.model.llm.providers import ModelNames

    class Reporting:
        def list_models(self, provider, *, api_key, protocol):
            return ModelNames(("gemini-3.5-flash-lite", "mystery-model"), {"gemini-3.5-flash-lite": 1_048_576})

    environ = {"GEMINI_API_KEY": "g"}
    directory = _directory(tmp_path, environ, Reporting())
    directory.refresh("google")
    assert directory.cache.load("google").context_windows == {"gemini-3.5-flash-lite": 1_048_576}
    router = directory.router(LlmSettings())
    assert router.context_window("gemini-3.5-flash-lite") == 1_048_576
    assert router.context_limit("mystery-model") == 128_000
    # Settings still win over what the provider says.
    overridden = directory.router(LlmSettings(context_limits=("gemini-3.5-flash-lite=200000",)))
    assert overridden.context_limit("gemini-3.5-flash-lite") == 200_000
    shown = {item["name"]: item for item in directory.overview(LlmSettings(), environ)["models"]}
    assert shown["gemini-3.5-flash-lite"]["context_window"] == 1_048_576
