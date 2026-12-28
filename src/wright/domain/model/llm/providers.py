"""Model providers: where requests go, which key they carry, which API they speak.

The built-in providers are always present; a user may give one an endpoint
(Alibaba Qwen needs one), switch it off, or add providers of their own.
Templates prefill the "add provider" form and are not active until added.
Keys never live here: ``key_env`` names the environment variable that holds
one, and the user's ``~/.wright/.env`` sets it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any
from urllib.parse import urlparse

from .metadata import ModelMetadata

PROTOCOLS = ("auto", "chat", "responses", "messages")
# A model's own protocol is always a concrete one.
_MODEL_PROTOCOLS = PROTOCOLS[1:]
_MAX_MODEL_PROTOCOLS = 200
# The only sign-in Wright has; providers without one use a key or nothing.
SIGN_IN_CHATGPT = "chatgpt"
# How messages name each sign-in.
SIGN_IN_NAMES = {SIGN_IN_CHATGPT: "ChatGPT"}
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
# A key variable must look like one, so the secrets editor cannot be used to
# set PATH, WRIGHT_HOME or anything else ~/.wright/.env would load.
_KEY_ENV = re.compile(r"^[A-Z][A-Z0-9_]{0,59}_API_KEY$")
_MAX_NAME = 60


class ProviderConfigError(ValueError):
    """A provider entry that cannot be used."""


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    name: str
    # OpenAI- or Anthropic-compatible endpoint; None until the user sets one.
    base_url: str | None
    # Environment variable holding the key; empty when the endpoint takes none.
    key_env: str
    protocol: str = "auto"
    builtin: bool = False
    enabled: bool = True
    # Set when the provider also takes a sign-in instead of a key.
    sign_in: str = ""
    # Hosts that identify this provider; matched with their subdomains.
    hosts: tuple[str, ...] = ()
    # Built-in only: the endpoint depends on the user's account.
    needs_base_url: bool = False

    # Models whose protocol differs from the provider's, as (model, protocol).
    model_protocols: tuple[tuple[str, str], ...] = ()
    manual_models: tuple[str, ...] = ()

    def protocol_for(self, model: str | None = None) -> str:
        """The API ``model`` speaks: its own, the provider's, or derived from the endpoint's host."""
        if model:
            wanted = model.strip().lower()
            for name, protocol in self.model_protocols:
                if name.lower() == wanted:
                    return protocol
        if self.protocol != "auto":
            return self.protocol
        host = (urlparse(self.base_url or "").hostname or "").lower()
        if host == "api.openai.com":
            return "responses"
        if host == "api.anthropic.com":
            return "messages"
        return "chat"

    def serves(self, url: str) -> bool:
        host = (urlparse(url).hostname or "").lower()
        return any(host == item or host.endswith("." + item) for item in self.hosts)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "base_url": self.base_url,
            "key_env": self.key_env,
            "protocol": self.protocol,
            "builtin": self.builtin,
            "enabled": self.enabled,
            "sign_in": self.sign_in,
            "needs_base_url": self.needs_base_url,
            "model_protocols": dict(self.model_protocols),
            "manual_models": list(self.manual_models),
        }


BUILTIN_PROVIDERS: tuple[ProviderSpec, ...] = (
    ProviderSpec(
        "openai", "OpenAI", "https://api.openai.com/v1", "OPENAI_API_KEY",
        builtin=True, sign_in=SIGN_IN_CHATGPT, hosts=("api.openai.com",),
    ),
    ProviderSpec(
        "anthropic", "Anthropic", "https://api.anthropic.com/v1/", "ANTHROPIC_API_KEY",
        builtin=True, hosts=("api.anthropic.com",),
    ),
    ProviderSpec(
        "google", "Google", "https://generativelanguage.googleapis.com/v1beta/openai/",
        "GEMINI_API_KEY", builtin=True, hosts=("generativelanguage.googleapis.com",),
    ),
    ProviderSpec(
        "deepseek", "DeepSeek", "https://api.deepseek.com", "DEEPSEEK_API_KEY",
        builtin=True, hosts=("api.deepseek.com",),
    ),
    # Zhipu publishes no key variable name; ZAI_API_KEY is Wright's.
    ProviderSpec(
        "zhipu", "Zhipu", "https://api.z.ai/api/paas/v4/", "ZAI_API_KEY",
        builtin=True, hosts=("api.z.ai", "open.bigmodel.cn"),
    ),
    # The OpenAI-compatible endpoint contains the account's workspace id.
    ProviderSpec(
        "qwen", "Alibaba Qwen", None, "DASHSCOPE_API_KEY",
        builtin=True, hosts=("aliyuncs.com",), needs_base_url=True,
    ),
)

# Prefilled "add provider" choices. Their models come from the provider's list.
PROVIDER_TEMPLATES: tuple[ProviderSpec, ...] = (
    ProviderSpec("openrouter", "OpenRouter", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    ProviderSpec("moonshot", "Moonshot", "https://api.moonshot.ai/v1", "MOONSHOT_API_KEY"),
    ProviderSpec("siliconflow", "SiliconFlow", "https://api.siliconflow.cn/v1", "SILICONFLOW_API_KEY"),
    ProviderSpec("ollama", "Ollama", "http://localhost:11434/v1", ""),
)

_BUILTIN_IDS = frozenset(item.id for item in BUILTIN_PROVIDERS)
# What a user entry may change on a built-in provider.
_BUILTIN_FIELDS = frozenset({"base_url", "enabled", "manual_models"})
_CUSTOM_FIELDS = _BUILTIN_FIELDS | {"name", "key_env", "protocol", "model_protocols"}


def default_key_env(provider_id: str) -> str:
    return re.sub(r"[^A-Z0-9]", "_", provider_id.upper()) + "_API_KEY"


def check_base_url(value: object, label: str) -> str:
    text = str(value or "").strip()
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ProviderConfigError(f"{label} must be an http(s) URL")
    if parsed.username or parsed.password:
        raise ProviderConfigError(f"{label} must not contain credentials; put the key in its API key field")
    return text


def check_provider_id(value: object) -> str:
    text = str(value or "").strip()
    if not _ID.match(text):
        raise ProviderConfigError(
            "provider id must be 1-32 lowercase letters, digits or hyphens, starting with a letter or digit"
        )
    return text


def check_key_env(value: object, label: str) -> str:
    text = str(value or "").strip()
    if text and not _KEY_ENV.match(text):
        raise ProviderConfigError(f"{label} must be an uppercase variable name ending in _API_KEY")
    return text


def _builtin_entry(base: ProviderSpec, entry: Mapping[str, Any]) -> ProviderSpec:
    unknown = set(entry) - _BUILTIN_FIELDS
    if unknown:
        raise ProviderConfigError(f"{base.name} only takes base_url, enabled and manual_models, not {', '.join(sorted(unknown))}")
    result = base
    if "base_url" in entry:
        raw = entry["base_url"]
        result = replace(result, base_url=check_base_url(raw, f"{base.name} base_url") if raw else base.base_url)
    if "enabled" in entry:
        if not isinstance(entry["enabled"], bool):
            raise ProviderConfigError(f"{base.name} enabled must be true or false")
        result = replace(result, enabled=entry["enabled"])
    if "manual_models" in entry:
        result = replace(result, manual_models=_manual_models(base.id, entry["manual_models"]))
    return result


def _custom_entry(provider_id: str, entry: Mapping[str, Any]) -> ProviderSpec:
    unknown = set(entry) - _CUSTOM_FIELDS
    if unknown:
        raise ProviderConfigError(f"provider {provider_id} has unknown fields: {', '.join(sorted(unknown))}")
    name = str(entry.get("name") or provider_id).strip()[:_MAX_NAME] or provider_id
    base_url = check_base_url(entry.get("base_url"), f"provider {provider_id} base_url")
    key_env = check_key_env(entry.get("key_env", default_key_env(provider_id)), f"provider {provider_id} key_env")
    protocol = str(entry.get("protocol") or "auto").strip().lower()
    if protocol not in PROTOCOLS:
        raise ProviderConfigError(f"provider {provider_id} protocol must be one of: {', '.join(PROTOCOLS)}")
    enabled = entry.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ProviderConfigError(f"provider {provider_id} enabled must be true or false")
    host = (urlparse(base_url).hostname or "").lower()
    return ProviderSpec(
        provider_id, name, base_url, key_env, protocol=protocol, enabled=enabled, hosts=(host,),
        model_protocols=_model_protocols(provider_id, entry.get("model_protocols")),
        manual_models=_manual_models(provider_id, entry.get("manual_models")),
    )


def _manual_models(provider_id: str, value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or len(value) > 200:
        raise ProviderConfigError(f"provider {provider_id} manual_models must be a list of up to 200 model IDs")
    models: dict[str, str] = {}
    for model in value:
        if not isinstance(model, str) or not model or len(model) > 256 or any(char.isspace() for char in model):
            raise ProviderConfigError(f"provider {provider_id} has an invalid manual model ID")
        models.setdefault(model.lower(), model)
    return tuple(models.values())


def _model_protocols(provider_id: str, value: object) -> tuple[tuple[str, str], ...]:
    """``{"model": "messages"}``: models of one provider that speak another API."""
    if value is None:
        return ()
    if not isinstance(value, Mapping):
        raise ProviderConfigError(f"provider {provider_id} model_protocols must map model names to protocols")
    if len(value) > _MAX_MODEL_PROTOCOLS:
        raise ProviderConfigError(f"provider {provider_id} model_protocols takes at most {_MAX_MODEL_PROTOCOLS} models")
    result = []
    for name, protocol in value.items():
        model = str(name).strip()
        choice = str(protocol or "").strip().lower()
        if not model:
            raise ProviderConfigError(f"provider {provider_id} model_protocols has an empty model name")
        if choice not in _MODEL_PROTOCOLS:
            raise ProviderConfigError(
                f"provider {provider_id} model {model} protocol must be one of: {', '.join(_MODEL_PROTOCOLS)}"
            )
        result.append((model, choice))
    return tuple(result)


def providers_from_config(entries: Mapping[str, Any]) -> tuple[ProviderSpec, ...]:
    """Built-in providers with the user's changes, then the user's own, in file order."""
    if not isinstance(entries, Mapping):
        raise ProviderConfigError("providers must be an object keyed by provider id")
    builtin = []
    for base in BUILTIN_PROVIDERS:
        entry = entries.get(base.id)
        if entry is None:
            builtin.append(base)
            continue
        if not isinstance(entry, Mapping):
            raise ProviderConfigError(f"provider {base.id} must be an object")
        builtin.append(_builtin_entry(base, entry))
    custom = []
    seen_keys = {item.key_env for item in builtin}
    for provider_id, entry in entries.items():
        if provider_id in _BUILTIN_IDS:
            continue
        check_provider_id(provider_id)
        if not isinstance(entry, Mapping):
            raise ProviderConfigError(f"provider {provider_id} must be an object")
        spec = _custom_entry(provider_id, entry)
        if spec.key_env and spec.key_env in seen_keys and spec.key_env != "OPENAI_API_KEY":
            # Two providers sharing a key would send one provider's key to the other.
            raise ProviderConfigError(f"provider {provider_id} key_env {spec.key_env} is already used by another provider")
        if spec.key_env == "OPENAI_API_KEY":
            raise ProviderConfigError(f"provider {provider_id} cannot use OPENAI_API_KEY; it belongs to OpenAI")
        seen_keys.add(spec.key_env)
        custom.append(spec)
    return (*builtin, *custom)


class ProviderRegistry:
    def __init__(self, providers: Iterable[ProviderSpec] | None = None) -> None:
        items = tuple(providers) if providers is not None else BUILTIN_PROVIDERS
        self._providers = {item.id: item for item in items}

    @property
    def providers(self) -> tuple[ProviderSpec, ...]:
        return tuple(self._providers.values())

    def get(self, provider_id: str) -> ProviderSpec | None:
        return self._providers.get(provider_id)

    def ids(self) -> frozenset[str]:
        return frozenset(self._providers)

    def key_envs(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(item.key_env for item in self._providers.values() if item.key_env))


def is_builtin(provider_id: str) -> bool:
    return provider_id in _BUILTIN_IDS


__all__ = [
    "BUILTIN_PROVIDERS",
    "MODEL_KINDS",
    "PROTOCOLS",
    "PROVIDER_TEMPLATES",
    "SIGN_IN_CHATGPT",
    "SIGN_IN_NAMES",
    "ListedModels",
    "ModelNames",
    "ProviderConfigError",
    "ProviderRegistry",
    "ProviderSpec",
    "check_base_url",
    "check_key_env",
    "check_provider_id",
    "default_key_env",
    "is_builtin",
    "providers_from_config",
]


_EMBEDDING = re.compile(r"(embed|all-minilm|(?<![a-z])(bge|gte|m3e|e5|voyage)-)", re.IGNORECASE)
_RERANK = re.compile(r"rerank", re.IGNORECASE)
_TRANSCRIPTION = re.compile(r"(whisper|transcribe|sensevoice|paraformer|(?<![a-z])[a-z]*asr(?![a-z]))", re.IGNORECASE)
_SPEECH = re.compile(r"((?<![a-z])ttsd?(?![a-z])|cosyvoice|fish-speech|indextts)", re.IGNORECASE)
_IMAGE = re.compile(
    r"(dall-e|imagen|nano-banana|(?<![a-z])image(?![a-z])|kolors|flux|stable-diffusion|sdxl|seedream|cogview)", re.IGNORECASE,
)
# Models Wright has no use for: live voice, video, moderation.
_UNUSED = re.compile(
    r"(moderation|realtime|(?<![a-z])audio(?![a-z])|search-preview|veo|sora|(?<![a-z])live(?![a-z])|(?<![a-z])[ti]2v(?![a-z]))", re.IGNORECASE,
)
MODEL_KINDS = ("chat", "embedding", "rerank", "image", "transcription", "speech")


def model_kind(name: str) -> str:
    """One of ``MODEL_KINDS``, or ``other``, for a listed model name."""
    for kind, pattern in (
        ("rerank", _RERANK), ("embedding", _EMBEDDING), ("other", _UNUSED), ("transcription", _TRANSCRIPTION),
        ("speech", _SPEECH), ("image", _IMAGE),
    ):
        if pattern.search(name):
            return kind
    return "chat"


class ModelNames(tuple):
    """Model ids an endpoint listed, with any metadata it reported for them.

    A plain tuple of names to anything that only needs the ids.
    """

    context_windows: dict[str, int]
    metadata: dict[str, ModelMetadata]
    # What the endpoint itself says a model is for, where it says so.
    kinds: dict[str, str]

    def __new__(
        cls,
        names=(),
        context_windows: Mapping[str, int] | None = None,
        metadata: Mapping[str, ModelMetadata] | None = None,
        kinds: Mapping[str, str] | None = None,
    ) -> ModelNames:
        listed = super().__new__(cls, names)
        listed.kinds = dict(kinds or {})
        windows = {
            str(name): int(tokens) for name, tokens in (context_windows or {}).items() if int(tokens) > 0
        }
        meta: dict[str, ModelMetadata] = {}
        for name, item in (metadata or {}).items():
            key = str(name)
            if not item.is_empty():
                meta[key] = item
                if item.context_window and item.context_window > 0 and key not in windows:
                    windows[key] = item.context_window
        for key, tokens in windows.items():
            existing = meta.get(key)
            if existing is None:
                meta[key] = ModelMetadata(context_window=tokens)
            elif existing.context_window is None:
                meta[key] = replace(existing, context_window=tokens)
        listed.context_windows = windows
        listed.metadata = meta
        return listed


@dataclass(frozen=True)
class ListedModels:
    """A provider's model list as last fetched; ``error`` when that fetch failed.

    ``models`` holds chat models only; the others are kept apart so they never
    reach a chat picker.
    """

    models: tuple[str, ...]
    fetched_at: float
    error: str = ""
    # The credential kind the fetch used, and whether the provider turned it down.
    credential: str = ""
    refused: bool = False
    embedding: tuple[str, ...] = ()
    rerank: tuple[str, ...] = ()
    # Context windows the provider reported, by model name; most providers report none.
    context_windows: Mapping[str, int] = field(default_factory=dict)
    # Extra per-model metadata the provider reported (price, capabilities, release date).
    metadata: Mapping[str, ModelMetadata] = field(default_factory=dict)
    image: tuple[str, ...] = ()
    transcription: tuple[str, ...] = ()
    speech: tuple[str, ...] = ()

    def refuses(self, credential: str | None) -> bool:
        """The last fetch with this same credential was turned down."""
        return self.refused and credential is not None and credential == self.credential

    def as_dict(self) -> dict[str, Any]:
        return {
            "models": list(self.models), "fetched_at": self.fetched_at, "error": self.error,
            "credential": self.credential, "refused": self.refused,
            "embedding": list(self.embedding), "rerank": list(self.rerank), "image": list(self.image),
            "transcription": list(self.transcription), "speech": list(self.speech),
            "context_windows": dict(self.context_windows),
        }
