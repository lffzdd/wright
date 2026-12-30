"""Built-in model table, and the router from a picked model to its provider.

The table holds context windows and picker presets of common models. Values
come from each provider's official documentation on ``CATALOG_CHECKED``:

- Anthropic: https://platform.claude.com/docs/en/about-claude/models/overview
- OpenAI: https://developers.openai.com/api/docs/models
- Google: https://aistudio.google.com/docs/models
- DeepSeek: https://api-docs.deepseek.com/ and
  https://api-docs.deepseek.com/quick_start/pricing
- Zhipu: https://docs.z.ai/guides/overview/overview
- Alibaba Qwen: https://www.alibabacloud.com/help/en/model-studio/text-generation-model

A model with no published context window has ``None`` here and falls back to
``DEFAULT_CONTEXT_LIMIT``. Where a provider publishes a smaller input limit
than the context window (GPT-5, Qwen4 Max), the input limit is used.

A model is named either bare (``gpt-5``), which finds its provider through
this table or through the model lists fetched from providers, or as
``provider/model`` (``openrouter/anthropic/claude-x``), which names the
provider directly and accepts any model it serves.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from ....common.errors import coded
from ...gateway.credentials import (
    API_KEY,
    Credential,
    CredentialError,
    CredentialKind,
    CredentialSource,
)
from .metadata import MetadataCatalog, ModelCapability, ModelMetadata, merge_metadata
from .model_names import (
    effort_levels_by_name,
    name_and_bare,
    normalize_model_name,
    snapshot_family,
)
from .providers import PROTOCOLS, SIGN_IN_NAMES, ProviderRegistry, ProviderSpec

CATALOG_CHECKED = "2026-11-18"
DEFAULT_CONTEXT_LIMIT = 128_000
# A larger window is not filled unless the user asks for it: a long conversation costs
# more on every request, and models find less in it. Claude Code draws the line here too.
AUTO_CONTEXT_LIMIT = 400_000


_VTR: tuple[ModelCapability, ...] = ("vision", "tools", "reasoning")
_VT: tuple[ModelCapability, ...] = ("vision", "tools")
_TR: tuple[ModelCapability, ...] = ("tools", "reasoning")


@dataclass(frozen=True)
class CatalogModel:
    name: str
    provider: str
    context_window: int | None = None
    # Offered by the model picker when llm.models is empty.
    preset: bool = False
    capabilities: tuple[ModelCapability, ...] = ()


_M = 1_000_000


def _models(
    provider: str,
    windows: Mapping[str, int | None],
    presets: Iterable[str] = (),
    *,
    default_capabilities: tuple[ModelCapability, ...] = (),
    capabilities: Mapping[str, tuple[ModelCapability, ...]] | None = None,
) -> dict[str, CatalogModel]:
    chosen = set(presets)
    unknown = chosen - set(windows)
    if unknown:
        raise ValueError(f"presets not in the {provider} table: {sorted(unknown)}")
    overrides = capabilities or {}
    unknown_caps = set(overrides) - set(windows)
    if unknown_caps:
        raise ValueError(f"capabilities not in the {provider} table: {sorted(unknown_caps)}")
    return {
        name: CatalogModel(
            name, provider, window, name in chosen, overrides.get(name, default_capabilities),
        )
        for name, window in windows.items()
    }


_CATALOG: dict[str, CatalogModel] = {
    **_models("anthropic", {
        "claude-opus-5-5": _M, "claude-fable-5-2": _M, "claude-sonnet-5-5": _M,
        "claude-mythos-5-2": _M, "claude-fable-5-1": _M, "claude-mythos-5-1": None,
        "claude-fable-5": _M, "claude-mythos-5": None,
        "claude-opus-5": _M, "claude-opus-4-8": _M, "claude-opus-4-7": _M, "claude-opus-4-6": _M,
        "claude-opus-4-5": 200_000, "claude-sonnet-5": _M, "claude-sonnet-4-6": _M,
        "claude-sonnet-4-5": 200_000, "claude-haiku-5-5": _M, "claude-haiku-4-5": 200_000,
    }, presets=("claude-opus-5-5", "claude-fable-5-2", "claude-sonnet-5-5"), default_capabilities=_VTR),
    **_models("openai", {
        "gpt-6.2-astra": 1_050_000, "gpt-6.2-sol": 1_050_000, "gpt-6-luna": 1_050_000,
        "gpt-6-astra": None, "gpt-6.1-sol": None, "gpt-6.1-terra": 1_050_000, "gpt-6-sol": None,
        "gpt-5.6-sol": None, "gpt-5.6-terra": None, "gpt-5.6-luna": None,
        "gpt-5.5": 1_050_000, "gpt-5.5-pro": None, "gpt-5.4": 1_050_000, "gpt-5.4-pro": None,
        "gpt-5.4-mini": None, "gpt-5.4-nano": None, "gpt-5.3-codex": None,
        "gpt-5.2": None, "gpt-5.2-pro": None, "gpt-5.1": None,
        # 400K context, of which at most 272K is input.
        "gpt-5": 272_000, "gpt-5-mini": None, "gpt-5-nano": None, "gpt-5-pro": None,
        "gpt-4.1": 1_047_576, "gpt-4.1-mini": None, "gpt-4o": 128_000, "gpt-4o-mini": None,
        "o3": 200_000, "o3-pro": None,
    }, presets=("gpt-6.2-astra", "gpt-6.2-sol", "gpt-6-luna"), default_capabilities=_VTR, capabilities={
        "gpt-4.1": _VT, "gpt-4.1-mini": _VT, "gpt-4o": _VT, "gpt-4o-mini": _VT,
    }),
    **_models("google", {
        "gemini-4-carbon": _M, "gemini-4-argon": _M, "gemini-4-neon": _M,
        "gemini-4-hydrogen": 1_048_576, "gemini-3.8-flash": 1_048_576,
        "gemini-3.6-flash": None, "gemini-3.5-flash-lite": None, "gemini-3.1-flash-lite": None,
        "gemini-3.1-pro-preview": None, "gemini-3-flash-preview": None,
        "gemini-2.5-pro": 1_048_576, "gemini-2.5-flash": None, "gemini-2.5-flash-lite": None,
    }, presets=("gemini-4-carbon", "gemini-3.8-flash", "gemini-4-hydrogen"), default_capabilities=_VTR),
    **_models("deepseek", {
        "deepseek-v4-pro": _M, "deepseek-flash": _M,
        # Older names DeepSeek still serves as deepseek-flash.
        "deepseek-v4-flash": _M, "deepseek-v4-flash-vision-exp": _M,
    }, presets=("deepseek-v4-pro", "deepseek-flash"), default_capabilities=_TR, capabilities={
        "deepseek-v4-flash-vision-exp": _VTR,
    }),
    **_models("zhipu", {
        "glm-5.3": _M, "glm-5.3-flash": _M, "glm-5.3-flashx": _M,
        "glm-5.2": _M, "glm-5.1": 200_000, "glm-5": 200_000,
        "glm-4.7": 200_000, "glm-4.6": 200_000, "glm-4.5": None, "glm-4.5-air": None,
        "glm-4.7-flash": None, "glm-4.5-flash": None,
    }, presets=("glm-5.3", "glm-5.3-flash", "glm-5.3-flashx"), default_capabilities=_TR),
    **_models("qwen", {
        # 1M context, of which at most 991,808 is input.
        "qwen4-max": 991_808, "qwen3.7-plus": _M, "qwen3.8-flash": _M,
        "qwen3.8-max": _M, "qwen3.7-max": _M, "qwen-max": 128_000,
        "qwen3.6-plus": _M, "qwen3.5-plus": _M, "qwen3.6-flash": _M, "qwen3.5-flash": _M,
    }, presets=("qwen4-max", "qwen3.7-plus", "qwen3.8-flash"), default_capabilities=_TR, capabilities={
        "qwen-max": ("tools",),
    }),
}


# The small, quick model of each provider, for side work whose answer matters.
_SMALL_MODELS = {
    "anthropic": "claude-haiku-5-5",
    "openai": "gpt-6-luna",
    "google": "gemini-3.8-flash",
    "deepseek": "deepseek-flash",
    "zhipu": "glm-5.3-flash",
    "qwen": "qwen3.8-flash",
}


def small_model_name(provider_id: str) -> str:
    """The provider's small model, whether or not it can be used now."""
    return _SMALL_MODELS.get(provider_id, "")


class ModelRouteError(ValueError):
    """A model that cannot be reached with the current providers and keys."""


@dataclass(frozen=True)
class ModelRoute:
    """Where requests for one model go."""

    # What the user picked: ``gpt-5`` or ``openrouter/anthropic/claude-x``.
    ref: str
    # The name sent to the API.
    model: str
    provider: str
    base_url: str
    api_key: str
    protocol: str
    context_limit: int
    # "api_key", "none", or the id of the sign-in that supplied api_key.
    auth: CredentialKind = API_KEY
    # The only protocol the credential speaks; None allows any.
    fixed_protocol: str | None = None
    # api_key expires; route again before each request for a live one.
    refreshes: bool = False
    # Whether the model sees images; None when nothing says so.
    sees_images: bool | None = None
    # The reasoning effort levels it takes, and the one it uses when none is asked for ("" when not published).
    efforts: tuple[str, ...] = ()
    default_effort: str = ""


ProviderStatus = Literal["ready", "needs_key", "needs_base_url", "disabled"]


@dataclass(frozen=True)
class ProviderState:
    provider: ProviderSpec
    status: ProviderStatus
    credential: Credential | None


def parse_context_entry(entry: str) -> tuple[str, int]:
    """``model=tokens``."""
    name, sep, value = entry.partition("=")
    name, value = name.strip(), value.strip().replace("_", "")
    if not sep or not name or not value.isdigit() or int(value) <= 0:
        raise ValueError(f"context limit entry {entry!r} must look like model=tokens with tokens above 0")
    return name, int(value)


class ModelCatalog:
    def __init__(self, models: Mapping[str, CatalogModel] | None = None) -> None:
        self._models = {name.lower(): item for name, item in (models if models is not None else _CATALOG).items()}

    def model(self, name: str) -> CatalogModel | None:
        for candidate in name_and_bare(normalize_model_name(name)):
            found = self._models.get(candidate) or self._models.get(snapshot_family(candidate))
            if found is not None:
                return found
        return None

    def models(self) -> tuple[CatalogModel, ...]:
        """Every catalog model, in table order."""
        return tuple(self._models.values())

    def presets(self, provider_ids: Iterable[str]) -> tuple[str, ...]:
        wanted = set(provider_ids)
        return tuple(
            item.name for item in self._models.values()
            if item.preset and item.provider in wanted
        )


# https://platform.claude.com/docs/en/build-with-claude/effort: these use medium, every other Claude model high.
_CLAUDE_MEDIUM = frozenset({"claude-opus-5-6", "claude-opus-5-5", "claude-sonnet-5-6", "claude-haiku-5-5"})


def _claude_default_effort(model: str) -> str:
    return "medium" if snapshot_family(normalize_model_name(model)) in _CLAUDE_MEDIUM else "high"


def choose_protocol(route: ModelRoute, requested: str | None) -> str:
    """The protocol a request uses: the route's own unless one was asked for."""
    choice = (requested or "auto").strip().lower()
    if choice not in PROTOCOLS:
        raise ModelRouteError(f"protocol must be one of: {', '.join(PROTOCOLS)}")
    if choice == "auto":
        return route.protocol
    if route.fixed_protocol and choice != route.fixed_protocol:
        raise ModelRouteError(
            f"{route.ref} uses {SIGN_IN_NAMES.get(route.auth, route.auth)} sign-in, "
            f"which only speaks the {route.fixed_protocol} protocol"
        )
    return choice


class ModelRouter:
    """From a picked model to its provider, endpoint, credential and context window."""

    def __init__(
        self,
        providers: ProviderRegistry,
        credentials: CredentialSource,
        *,
        catalog: ModelCatalog | None = None,
        context_limit: int = 0,
        context_overrides: Mapping[str, int] | None = None,
        listed: Mapping[str, Iterable[str]] | None = None,
        disabled: Iterable[str] = (),
        listed_context: Mapping[str, Mapping[str, int]] | None = None,
        metadata: MetadataCatalog | None = None,
        listed_capabilities: Mapping[str, Mapping[str, Iterable[ModelCapability]]] | None = None,
        listed_metadata: Mapping[str, Mapping[str, ModelMetadata]] | None = None,
    ) -> None:
        self.providers = providers
        self.catalog = catalog or ModelCatalog()
        self._credentials = credentials
        self._disabled = frozenset(normalize_model_name(name) for name in disabled)
        self._default_limit = context_limit
        self._context = {normalize_model_name(name): tokens for name, tokens in (context_overrides or {}).items()}
        # Context windows providers reported with their lists, by provider id, then model.
        self._listed_context = {
            provider_id: {normalize_model_name(name): tokens for name, tokens in windows.items()}
            for provider_id, windows in (listed_context or {}).items()
        }
        self._listed_capabilities = {
            provider_id: {normalize_model_name(name): frozenset(items) for name, items in table.items()}
            for provider_id, table in (listed_capabilities or {}).items()
        }
        self._listed_metadata = {
            provider_id: {normalize_model_name(name): item for name, item in table.items()}
            for provider_id, table in (listed_metadata or {}).items()
        }
        self._metadata = metadata
        # Model lists fetched from providers, by provider id.
        self._listed = {
            provider_id: tuple(dict.fromkeys(str(name) for name in names))
            for provider_id, names in (listed or {}).items()
        }

    def state(self, provider: ProviderSpec) -> ProviderState:
        if not provider.enabled:
            return ProviderState(provider, "disabled", None)
        if not provider.base_url:
            return ProviderState(provider, "needs_base_url", None)
        credential = self._credentials.credential(provider)
        if credential is None:
            return ProviderState(provider, "needs_key", None)
        return ProviderState(provider, "ready", credential)

    @staticmethod
    def protocol(provider: ProviderSpec, credential: Credential | None, model: str | None = None) -> str:
        """The credential's own protocol, else the model's, else the provider's."""
        if credential is not None and credential.protocol:
            return credential.protocol
        return provider.protocol_for(model)

    def ready(self) -> tuple[ProviderSpec, ...]:
        return tuple(item for item in self.providers.providers if self.state(item).status == "ready")

    def listed(self, provider_id: str) -> tuple[str, ...]:
        return self._listed.get(provider_id, ())

    def context_limit(self, model: str) -> int:
        """How much of the model's window a conversation may fill.

        ``llm.context_limits`` is taken as it is. Otherwise ``llm.context_limit``, or
        AUTO_CONTEXT_LIMIT without one, up to the model's own window.
        """
        override = self.context_override(model)
        if override:
            return override
        window = self.context_window(model)
        if window is None:
            return self._default_limit or DEFAULT_CONTEXT_LIMIT
        return min(window, self._default_limit or AUTO_CONTEXT_LIMIT)

    def context_window(self, model: str) -> int | None:
        """What the provider reported in its model list, then live metadata, then the catalog."""
        found = self.reported_context(model) or self.metadata_context(model)
        if found:
            return found
        known = self.catalog.model(model)
        return (known.context_window or None) if known is not None else None

    def context_override(self, model: str) -> int | None:
        """Per-model ``llm.context_limits`` override, if configured."""
        for candidate in name_and_bare(normalize_model_name(model)):
            found = self._context.get(candidate) or self._context.get(snapshot_family(candidate))
            if found:
                return found
        return None

    def reported_context(self, ref: str) -> int | None:
        """The context window the serving provider reported for ``ref``, if any."""
        if not self._listed_context:
            return None
        try:
            provider, name = self.resolve(ref)
        except ModelRouteError:
            return None
        return self._listed_context.get(provider.id, {}).get(normalize_model_name(name))

    def metadata_context(self, ref: str) -> int | None:
        """The context window from the live public metadata catalog, if any."""
        if self._metadata is None or self._metadata.empty:
            return None
        provider_id: str | None = None
        name = ref
        try:
            provider, name = self.resolve(ref)
            provider_id = provider.id
        except ModelRouteError:
            pass
        found = self._metadata.lookup(name, provider=provider_id)
        return found.context_window if found is not None and found.context_window else None

    def sees_images(self, provider_id: str, model: str) -> bool | None:
        """What the provider's own list says, then live metadata, then the catalog; None when none does.

        Only what is known of this provider counts: another one may serve a
        model of the same name with or without images.
        """
        reported = self._listed_capabilities.get(provider_id, {}).get(normalize_model_name(model))
        if reported is not None:
            return "vision" in reported
        found = self._metadata.served_by(provider_id, model) if self._metadata is not None else None
        if found is not None and found.capabilities is not None:
            return "vision" in found.capabilities
        known = self.catalog.model(model)
        if known is None or known.provider != provider_id or not known.capabilities:
            return None
        return "vision" in known.capabilities

    def efforts(self, provider: ProviderSpec, model: str, protocol: str) -> tuple[tuple[str, ...], str]:
        """The reasoning effort levels of a model at this provider, and its default ("" when not published)."""
        reported = self._listed_metadata.get(provider.id, {}).get(normalize_model_name(model))
        found = self._metadata.served_by(provider.id, model) if self._metadata is not None else None
        known = merge_metadata(reported, found)
        levels = known.efforts
        if levels is None:
            # The Messages API has its own field for this, which a gateway need not know.
            levels = () if protocol == "messages" else effort_levels_by_name(model)
        default = known.default_effort
        if not default and provider.id == "anthropic":
            default = _claude_default_effort(model)
        return levels, default if default in levels else ""

    def resolve(self, ref: str) -> tuple[ProviderSpec, str]:
        """The provider and the API model name of ``ref``."""
        name = ref.strip()
        if not name:
            raise ModelRouteError("model name cannot be empty")
        head, sep, rest = name.partition("/")
        explicit = self.providers.get(head) if sep and rest.strip() else None
        if explicit is not None:
            return self._usable(explicit, name), rest.strip()
        known = self.catalog.model(name)
        if known is not None:
            provider = self.providers.get(known.provider)
            if provider is not None and provider.enabled:
                return provider, name
        wanted = normalize_model_name(name)
        serving = [
            provider for provider in self.providers.providers
            if provider.enabled and any(normalize_model_name(item) == wanted for item in self.listed(provider.id))
        ]
        if len(serving) == 1:
            return serving[0], name
        if len(serving) > 1:
            choices = ", ".join(f"{item.id}/{name}" for item in serving)
            raise ModelRouteError(f"{name} is served by several providers; pick one of {choices}")
        if known is not None:
            provider = self.providers.get(known.provider)
            label = provider.name if provider is not None else known.provider
            raise ModelRouteError(f"{label} is switched off; turn it on in Settings > Models to use {name}")
        raise coded(ModelRouteError(
            f"No provider serves {name}; add its provider in Settings > Models, "
            "then pick the model as provider/model"
        ), "error.model_unknown", model=name)

    def model_enabled(self, provider: str, name: str) -> bool:
        return normalize_model_name(f"{provider}/{name}") not in self._disabled

    def route(self, ref: str) -> ModelRoute:
        provider, model = self.resolve(ref)
        if not self.model_enabled(provider.id, model):
            raise ModelRouteError(f"{ref.strip()} is disabled in Settings > Models")
        state = self.state(provider)
        if state.status == "needs_base_url":
            raise ModelRouteError(f"{provider.name} needs its endpoint; set it in Settings > Models to use {ref.strip()}")
        if state.status == "needs_key" or state.credential is None:
            label = SIGN_IN_NAMES.get(provider.sign_in, provider.sign_in)
            extra = f" or sign in with {label}" if provider.sign_in else ""
            raise coded(
                ModelRouteError(f"Set {provider.key_env}{extra} to use {provider.name} ({ref.strip()})"),
                "error.key_or_sign_in_missing" if provider.sign_in else "error.key_missing",
                provider=provider.name, key_env=provider.key_env, model=ref.strip(),
            )
        credential = state.credential
        try:
            secret = self._credentials.secret(provider, credential)
        except CredentialError as exc:
            raise ModelRouteError(str(exc)) from exc
        protocol = self.protocol(provider, credential, model)
        efforts, default_effort = self.efforts(provider, model, protocol)
        return ModelRoute(
            ref=ref.strip(),
            model=model,
            provider=provider.id,
            base_url=str(provider.base_url),
            # The OpenAI SDK needs some key even for an endpoint that takes none.
            api_key=secret or "unused",
            protocol=protocol,
            context_limit=self.context_limit(ref),
            auth=credential.kind,
            fixed_protocol=credential.protocol,
            refreshes=credential.refreshes,
            sees_images=self.sees_images(provider.id, model),
            efforts=efforts,
            default_effort=default_effort,
        )

    def display_ref(self, provider_id: str, model: str) -> str:
        """The shortest name that routes back to this provider and model."""
        known = self.catalog.model(model)
        if known is not None and known.provider == provider_id and known.name == model:
            return model
        return f"{provider_id}/{model}"

    def small_model(self, provider_id: str) -> str:
        """The provider's small model if it can be used now, else ""."""
        name = _SMALL_MODELS.get(provider_id, "")
        listed = self.listed(provider_id)
        if not name or not self.model_enabled(provider_id, name):
            return ""
        if listed and normalize_model_name(name) not in {normalize_model_name(item) for item in listed}:
            return ""
        return f"{provider_id}/{name}"

    def presets(self) -> tuple[str, ...]:
        """Catalog presets of every ready provider."""
        return self.catalog.presets(item.id for item in self.ready())

    def _usable(self, provider: ProviderSpec, ref: str) -> ProviderSpec:
        if not provider.enabled:
            raise ModelRouteError(f"{provider.name} is switched off; turn it on in Settings > Models to use {ref}")
        return provider


__all__ = [
    "AUTO_CONTEXT_LIMIT",
    "CATALOG_CHECKED",
    "DEFAULT_CONTEXT_LIMIT",
    "CatalogModel",
    "ModelCapability",
    "ModelCatalog",
    "ModelRoute",
    "ModelRouteError",
    "ModelRouter",
    "ProviderState",
    "ProviderStatus",
    "choose_protocol",
    "parse_context_entry",
]
