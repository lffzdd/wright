"""Model routing: providers, keys, context windows and picker presets."""

from __future__ import annotations

import threading
from copy import copy
from types import SimpleNamespace

import pytest

from wright.application.models import EnvironmentCredentials
from wright.application.session.service import SessionServiceError, set_session_model
from wright.domain.gateway.credentials import CredentialError
from wright.domain.model.llm.catalog import (
    AUTO_CONTEXT_LIMIT,
    DEFAULT_CONTEXT_LIMIT,
    ModelCatalog,
    ModelRouteError,
    ModelRouter,
    choose_protocol,
    parse_context_entry,
)
from wright.domain.model.llm.model_adapters import available_models
from wright.domain.model.llm.pricing import _CATALOG as PRICED
from wright.domain.model.llm.providers import (
    BUILTIN_PROVIDERS,
    ProviderRegistry,
    ProviderSpec,
    providers_from_config,
)
from wright.domain.model.session import Session
from wright.infrastructure.llm.llm import LLMClient

KEYS = {"OPENAI_API_KEY": "sk-openai", "DEEPSEEK_API_KEY": "sk-deepseek", "ANTHROPIC_API_KEY": "sk-ant"}
QWEN_URL = "https://ws1.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1"


def _router(keys=KEYS, overrides=None, providers=None, listed=None, context_limit=0) -> ModelRouter:
    registry = ProviderRegistry(providers_from_config(providers or {}))
    return ModelRouter(
        registry, EnvironmentCredentials(keys),
        context_limit=context_limit, context_overrides=overrides, listed=listed,
    )


def test_every_priced_model_is_in_the_catalog_with_a_known_provider():
    catalog = ModelCatalog()
    provider_ids = {item.id for item in BUILTIN_PROVIDERS}
    for name in PRICED:
        found = catalog.model(name)
        assert found is not None, name
        assert found.provider in provider_ids


def test_catalog_model_goes_to_its_provider_with_its_own_key():
    route = _router().route("deepseek-v4-pro")
    assert route.base_url == "https://api.deepseek.com"
    assert route.api_key == "sk-deepseek"
    assert route.provider == "deepseek"
    assert route.context_limit == AUTO_CONTEXT_LIMIT


def test_gateway_prefix_and_dated_snapshot_find_the_family():
    router = _router()
    assert router.route("anthropic/claude-haiku-4-5-20251001").base_url == "https://api.anthropic.com/v1/"
    assert router.context_limit("claude-haiku-4-5-20251001") == 200_000


def test_missing_provider_key_fails_without_falling_back_to_openai_key():
    with pytest.raises(ModelRouteError, match="ZAI_API_KEY"):
        _router().route("glm-5.3")


def test_a_custom_provider_sits_beside_the_built_in_ones():
    providers = {"gateway": {"name": "Gateway", "base_url": "https://gateway.example/v1"}}
    router = _router(keys={**KEYS, "GATEWAY_API_KEY": "sk-gw"}, providers=providers)
    route = router.route("gateway/anthropic/claude-x")
    assert (route.base_url, route.api_key, route.provider) == ("https://gateway.example/v1", "sk-gw", "gateway")
    # The provider prefix is stripped from the name sent to the API.
    assert route.model == "anthropic/claude-x"
    assert route.ref == "gateway/anthropic/claude-x"
    assert route.protocol == "chat"
    # Built-in providers keep working with their own keys.
    assert router.route("deepseek-v4-pro").api_key == "sk-deepseek"
    with pytest.raises(ModelRouteError, match="GATEWAY_API_KEY"):
        _router(providers=providers).route("gateway/m")


def test_unknown_model_is_found_in_a_fetched_model_list():
    providers = {"gateway": {"base_url": "https://gateway.example/v1"}, "other": {"base_url": "https://other.example/v1"}}
    keys = {"GATEWAY_API_KEY": "a", "OTHER_API_KEY": "b"}
    router = _router(keys=keys, providers=providers, listed={"gateway": ["my-local-model"]})
    assert router.route("my-local-model").provider == "gateway"
    both = _router(keys=keys, providers=providers, listed={"gateway": ["m"], "other": ["m"]})
    with pytest.raises(ModelRouteError, match="gateway/m, other/m"):
        both.route("m")
    with pytest.raises(ModelRouteError, match="No provider serves"):
        _router().route("my-local-model")


def test_qwen_endpoint_depends_on_the_account_so_it_needs_one():
    with pytest.raises(ModelRouteError, match="needs its endpoint"):
        _router(keys={"DASHSCOPE_API_KEY": "x"}).route("qwen4-max")
    route = _router(keys={"DASHSCOPE_API_KEY": "x"}, providers={"qwen": {"base_url": QWEN_URL}}).route("qwen4-max")
    assert (route.provider, route.base_url) == ("qwen", QWEN_URL)


def test_a_switched_off_provider_routes_nothing():
    router = _router(providers={"deepseek": {"enabled": False}})
    with pytest.raises(ModelRouteError, match="switched off"):
        router.route("deepseek-flash")
    with pytest.raises(ModelRouteError, match="switched off"):
        router.route("deepseek/deepseek-flash")


def test_a_provider_without_a_key_sends_a_placeholder():
    router = _router(providers={"local": {"base_url": "http://localhost:11434/v1", "key_env": ""}})
    route = router.route("local/qwen3:8b")
    assert route.auth == "none" and route.api_key == "unused" and route.model == "qwen3:8b"


def test_protocol_follows_the_provider_unless_asked():
    router = _router(providers={"proxy": {"base_url": "https://proxy.example", "protocol": "messages"}},
                     keys={"PROXY_API_KEY": "k", **KEYS})
    assert router.route("proxy/claude-x").protocol == "messages"
    assert router.route("gpt-4o").protocol == "responses"
    assert router.route("claude-opus-5-5").protocol == "messages"
    assert router.route("deepseek-flash").protocol == "chat"
    assert choose_protocol(router.route("gpt-4o"), "chat") == "chat"
    with pytest.raises(ModelRouteError):
        choose_protocol(router.route("gpt-4o"), "smoke-signals")


def test_a_model_can_speak_another_protocol_than_its_provider():
    router = _router(
        providers={"gw": {"base_url": "https://gw.example/v1", "protocol": "chat",
                          "model_protocols": {"Anthropic/Claude-X": "messages"}}},
        keys={"GW_API_KEY": "k"},
    )
    # The override matches the name sent to the API, ignoring case.
    assert router.route("gw/anthropic/claude-x").protocol == "messages"
    assert router.route("gw/openai/gpt-x").protocol == "chat"
    assert router.providers.get("gw").as_dict()["model_protocols"] == {"Anthropic/Claude-X": "messages"}


class _OtherSignIn:
    id = "acme"
    protocol = "messages"

    def __init__(self, token: str = "acme-token") -> None:
        self._token = token

    def available(self) -> bool:
        return True

    def token(self) -> str:
        if not self._token:
            raise CredentialError("acme sign-in expired")
        return self._token


def test_any_sign_in_can_stand_in_for_a_key_and_fix_the_protocol():
    acme = ProviderSpec("acme", "Acme", "https://api.acme.example/v1", "ACME_API_KEY", sign_in="acme")
    router = ModelRouter(ProviderRegistry([acme]), EnvironmentCredentials({}, [_OtherSignIn()]))
    route = router.route("acme/model-1")
    assert (route.auth, route.api_key, route.protocol) == ("acme", "acme-token", "messages")
    assert route.fixed_protocol == "messages" and route.refreshes
    with pytest.raises(ModelRouteError, match="only speaks the messages protocol"):
        choose_protocol(route, "chat")
    # A key still wins, and then any protocol may be asked for.
    keyed = ModelRouter(ProviderRegistry([acme]), EnvironmentCredentials({"ACME_API_KEY": "k"}, [_OtherSignIn()]))
    assert keyed.route("acme/model-1").auth == "api_key"
    assert choose_protocol(keyed.route("acme/model-1"), "chat") == "chat"
    expired = ModelRouter(ProviderRegistry([acme]), EnvironmentCredentials({}, [_OtherSignIn("")]))
    with pytest.raises(ModelRouteError, match="expired"):
        expired.route("acme/model-1")


@pytest.mark.parametrize(("entries", "message"), [
    ({"x": {"base_url": "ftp://x"}}, "http"),
    ({"x": {"base_url": "https://u:p@x.example"}}, "credentials"),
    ({"X!": {"base_url": "https://x.example"}}, "provider id"),
    ({"x": {"base_url": "https://x.example", "key_env": "PATH"}}, "_API_KEY"),
    ({"x": {"base_url": "https://x.example", "key_env": "OPENAI_API_KEY"}}, "belongs to OpenAI"),
    ({"x": {"base_url": "https://x.example", "key_env": "DEEPSEEK_API_KEY"}}, "already used"),
    ({"x": {"base_url": "https://x.example", "protocol": "grpc"}}, "protocol"),
    ({"openai": {"base_url": "https://x.example", "key_env": "X_API_KEY"}}, "only takes"),
    ({"x": {"base_url": "https://x.example", "surprise": 1}}, "unknown fields"),
    ({"x": {"base_url": "https://x.example", "model_protocols": ["m"]}}, "map model names"),
    ({"x": {"base_url": "https://x.example", "model_protocols": {"m": "auto"}}}, "protocol must be one of"),
    ({"openai": {"model_protocols": {"gpt-5": "chat"}}}, "only takes"),
])
def test_provider_entries_are_checked(entries, message):
    with pytest.raises(ValueError, match=message):
        providers_from_config(entries)


def test_display_ref_is_bare_only_for_the_catalog_owner():
    router = _router()
    assert router.display_ref("openai", "gpt-4o") == "gpt-4o"
    assert router.display_ref("deepseek", "gpt-4o") == "deepseek/gpt-4o"
    assert router.display_ref("openai", "gpt-new") == "openai/gpt-new"


def test_context_limit_precedence():
    assert _router().context_limit("my-local-model") == DEFAULT_CONTEXT_LIMIT
    assert _router().context_limit("gpt-4o") == 128_000
    # A window this large is not filled unless the user asks for it.
    assert _router().context_limit("claude-opus-5-5") == AUTO_CONTEXT_LIMIT
    assert _router(context_limit=1_000_000).context_limit("claude-opus-5-5") == 1_000_000
    # What the user picked never goes past the model's own window.
    assert _router(context_limit=1_000_000).context_limit("gpt-4o") == 128_000
    assert _router(context_limit=64_000).context_limit("my-local-model") == 64_000
    # A published window of None falls back to the default.
    assert _router().context_limit("gpt-5-mini") == DEFAULT_CONTEXT_LIMIT
    assert _router(context_limit=64_000).context_limit("claude-opus-5-5") == 64_000
    per_model = _router(context_limit=64_000, overrides={"Claude-Opus-5-5": 500_000})
    assert per_model.context_limit("claude-opus-5-5") == 500_000
    assert per_model.context_limit("anthropic/claude-opus-5-5") == 500_000
    assert per_model.context_limit("gpt-4o") == 64_000


@pytest.mark.parametrize(("entry", "expected"), [
    ("my-model=64000", ("my-model", 64000)),
    (" my-model = 1_000_000 ", ("my-model", 1_000_000)),
])
def test_parse_context_entry(entry, expected):
    assert parse_context_entry(entry) == expected


@pytest.mark.parametrize("entry", ["my-model", "=5", "m=0", "m=-1", "m=lots"])
def test_parse_context_entry_rejects_malformed(entry):
    with pytest.raises(ValueError):
        parse_context_entry(entry)


def test_presets_follow_ready_providers():
    assert _router(keys={"DEEPSEEK_API_KEY": "x"}).presets() == ("deepseek-v4-pro", "deepseek-flash")
    # Qwen has a key but no endpoint, so it offers nothing until it has one.
    assert _router(keys={"DASHSCOPE_API_KEY": "x"}).presets() == ()
    assert _router(keys={}).presets() == ()
    with_endpoint = _router(keys={"DASHSCOPE_API_KEY": "x"}, providers={"qwen": {"base_url": QWEN_URL}})
    assert with_endpoint.presets() == ("qwen4-max", "qwen3.7-plus", "qwen3.8-flash")


def test_available_models_prefers_configured_list_over_presets():
    presets = ("a", "b")
    assert available_models("b", (), presets) == ("a", "b")
    assert available_models("x", (), presets) == ("x", "a", "b")
    assert available_models("x", ("m",), presets) == ("x", "m")


def _client(model="gpt-6.2-sol", router=None) -> LLMClient:
    router = router or _router()
    route = router.route(model)
    client = LLMClient(
        base_url=route.base_url, api_key=route.api_key, model=model,
        context_limit=route.context_limit,
    )
    client.router = router.route
    return client


def test_retarget_moves_to_the_new_provider_and_undo_restores():
    client = _client()
    assert client.transport_name == "responses"
    sdk = client.client
    undo = client.retarget("claude-sonnet-5-5")
    assert client.base_url == "https://api.anthropic.com/v1/"
    assert client.transport_name == "messages"
    assert client.model == "claude-sonnet-5-5"
    assert client.client is not sdk
    undo()
    assert (client.base_url, client.model, client.transport_name) == ("https://api.openai.com/v1", "gpt-6.2-sol", "responses")
    assert client.client is sdk


def test_retarget_same_provider_keeps_the_sdk_client_and_updates_context():
    client = _client("gpt-4o")
    sdk = client.client
    client.retarget("gpt-6.2-astra")
    assert client.client is sdk
    assert client.context_limit == AUTO_CONTEXT_LIMIT


def test_unreachable_model_leaves_the_client_unchanged():
    client = _client()
    with pytest.raises(ModelRouteError):
        client.retarget("glm-5.3")
    assert client.model == "gpt-6.2-sol"


def test_retargeting_a_copy_leaves_the_shared_client_alone():
    shared = _client()
    run = copy(shared)
    run.retarget("deepseek-flash")
    assert shared.base_url == "https://api.openai.com/v1"
    assert shared.model == "gpt-6.2-sol"
    assert run.base_url == "https://api.deepseek.com"


def _runtime(client, tmp_path):
    idle = threading.Event()
    idle.set()
    session = Session.create("goal", tmp_path)
    session.llm_transport = client.transport_name
    return SimpleNamespace(
        agent_idle=idle, llm=client, session_state=session,
        agent=SimpleNamespace(llm=client, checkpoint_store=None), publisher=None,
    )


def test_switching_model_moves_the_session_to_the_new_provider(tmp_path):
    runtime = _runtime(_client(), tmp_path)
    set_session_model(runtime, "deepseek-v4-pro")
    assert runtime.llm.base_url == "https://api.deepseek.com"
    assert runtime.session_state.model_name == "deepseek-v4-pro"
    assert runtime.session_state.llm_transport == "chat"


def test_switch_refused_when_history_needs_the_responses_api(tmp_path):
    runtime = _runtime(_client(), tmp_path)
    runtime.session_state.model_name = "gpt-6.2-sol"
    runtime.session_state.append_message({
        "role": "assistant", "content": "hi",
        "provider_state": {"responses_output": [{"type": "message"}]},
    })
    with pytest.raises(SessionServiceError, match="Responses API"):
        set_session_model(runtime, "claude-sonnet-5-5")
    assert runtime.llm.base_url == "https://api.openai.com/v1"
    assert runtime.llm.model == "gpt-6.2-sol"
    assert runtime.session_state.model_name == "gpt-6.2-sol"
    # Another Responses model is fine.
    set_session_model(runtime, "gpt-6-luna")
    assert runtime.llm.model == "gpt-6-luna"


def test_switch_to_unreachable_model_reports_the_missing_key(tmp_path):
    runtime = _runtime(_client(), tmp_path)
    with pytest.raises(SessionServiceError, match="ZAI_API_KEY"):
        set_session_model(runtime, "glm-5.3")
    assert runtime.llm.model == "gpt-6.2-sol"


def test_a_provider_prefix_never_reaches_the_api(monkeypatch):
    router = _router(keys={"GW_API_KEY": "k"}, providers={"gw": {"base_url": "https://gw.example/v1"}})
    route = router.route("gw/vendor/model-x")
    client = LLMClient(
        base_url=route.base_url, api_key=route.api_key, model=route.ref,
        context_limit=route.context_limit, route=route,
    )
    client.router = router.route
    assert client.model == "gw/vendor/model-x"
    assert client.api_model == "vendor/model-x"
    sent = []
    monkeypatch.setattr(client, "_call_stream", lambda messages, options, model: sent.append(model) or iter(()))
    list(client([{"role": "user", "content": "hi"}]))
    assert sent == ["vendor/model-x"]


def test_session_picker_asks_the_runtime_each_time(tmp_path):
    from wright.application.session.service import SessionService

    offered = [("a",)]
    runtime = SimpleNamespace(
        session_state=Session.create("goal", tmp_path),
        model_choices=lambda: offered[0],
    )
    service = SessionService.__new__(SessionService)
    service.runtime = runtime
    assert service.model_choices() == ("a",)
    # A key added or a sign-in after the session started shows up without a restart.
    offered[0] = ("a", "b")
    assert service.model_choices() == ("a", "b")


def test_a_resumed_responses_conversation_stays_on_responses(tmp_path):
    from wright.application.composition.runtime import (
        RuntimeConfig,
        _create_llm_clients,
    )
    from wright.domain.model.settings import LlmSettings

    session = Session.create("goal", tmp_path)
    fresh, _ = _create_llm_clients(
        RuntimeConfig(workspace=tmp_path), session, "deepseek-flash", None, None,
        llm=LlmSettings(), router=_router(),
    )
    assert fresh.transport_name == "chat"
    session.append_message({
        "role": "assistant", "content": "hi",
        "provider_state": {"responses_output": [{"type": "message"}]},
    })
    resumed, _ = _create_llm_clients(
        RuntimeConfig(workspace=tmp_path), session, "gpt-4o", None, None,
        llm=LlmSettings(), router=_router(),
    )
    assert resumed.transport_name == "responses"
    assert session.llm_transport == "responses"


@pytest.mark.parametrize("chosen, used", [(None, "low"), ("high", "high"), ("no-such-level", "low")])
def test_the_effort_chosen_in_a_session_wins_over_the_setting(tmp_path, chosen, used):
    from wright.application.composition.runtime import (
        RuntimeConfig,
        _create_llm_clients,
    )
    from wright.domain.model.settings import LlmSettings

    session = Session.create("goal", tmp_path)
    session.reasoning_effort = chosen
    llm, _ = _create_llm_clients(
        RuntimeConfig(workspace=tmp_path), session, "gpt-4o", None, None,
        llm=LlmSettings(reasoning_effort="low", plan_model="gpt-4o"), router=_router(),
    )
    assert (llm.reasoning_effort, llm.plan_client.reasoning_effort) == (used, used)


def test_a_running_session_offers_models_from_the_settings_as_they_are_now(monkeypatch, tmp_path):
    from wright.application.composition import runtime as assembly
    from wright.domain.model.settings import LlmSettings, SettingsError, WrightSettings

    started = LlmSettings(models=("old",))
    now = [WrightSettings(llm=LlmSettings(models=("new",)))]

    def load(root):
        if isinstance(now[0], Exception):
            raise now[0]
        return now[0]

    monkeypatch.setattr(assembly, "load_settings", load)
    monkeypatch.setattr(assembly, "model_choices", lambda llm: llm.models)
    assert assembly.live_model_choices(tmp_path, started) == ("new",)
    # A broken settings file keeps what the session started with.
    now[0] = SettingsError("bad file")
    assert assembly.live_model_choices(tmp_path, started) == ("old",)


def test_the_small_model_of_a_provider_must_be_offered_there():
    assert _router().small_model("openai") == "openai/gpt-6-luna"
    assert _router(listed={"openai": ("gpt-6.2-sol",)}).small_model("openai") == ""
    assert _router().small_model("ollama") == ""
    catalog = ModelCatalog()
    for provider in ("anthropic", "openai", "google", "deepseek", "zhipu", "qwen"):
        assert catalog.model(_router().small_model(provider).partition("/")[2]) is not None
