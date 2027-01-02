"""Fetch the models an endpoint offers from its ``/models`` route."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from ...core.lazy_import import lazy_module
from ...domain.gateway.provider_config import ModelListError
from ...domain.model.llm.metadata import ModelCapability, ModelMetadata, merge_metadata
from ...domain.model.llm.model_names import known_efforts
from ...domain.model.llm.pricing import ModelPrice
from ...domain.model.llm.providers import ModelNames, ProviderSpec, model_kind

# Loaded by the first request sent from here.
httpx = lazy_module("httpx")

_TIMEOUT = 15.0
_MAX_MODELS = 2_000
_MAX_PAGES = 20
# Fields an endpoint may use for a model's context window, by provider family.
_WINDOW_KEYS = ("context_length", "context_window", "max_context_length", "max_input_tokens", "inputTokenLimit")
_GOOGLE_HOST = "generativelanguage.googleapis.com"
# Names such as "Kwai-Kolors/Kolors" do not tell what a model is for; SiliconFlow's list does when it is asked.
_SILICONFLOW_HOSTS = frozenset({"api.siliconflow.cn", "api.siliconflow.com"})
_SILICONFLOW_KINDS = (
    ("other", {"type": "audio"}), ("other", {"type": "video"}), ("image", {"type": "image"}),
    ("speech", {"sub_type": "text-to-speech"}), ("transcription", {"sub_type": "speech-to-text"}),
)
_ISO_DATE_PREFIX = re.compile(r"^(\d{4}-\d{2}-\d{2})")
# Ignore placeholder timestamps (0, 1, etc.) from local stubs; accept 2020-01-01 onward.
_MIN_CREATED_EPOCH = 1_577_836_800


class HttpModelLister:
    def __init__(self, http: httpx.Client | None = None) -> None:
        self._http = http

    def list_models(self, provider: ProviderSpec, *, api_key: str, protocol: str) -> ModelNames:
        if not provider.base_url:
            raise ModelListError(f"{provider.name} has no endpoint")
        url = provider.base_url.rstrip("/") + "/models"
        if protocol == "messages":
            headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
        else:
            headers = {"Authorization": f"Bearer {api_key}"}
        names: list[str] = []
        windows: dict[str, int] = {}
        metadata: dict[str, ModelMetadata] = {}
        params: dict[str, Any] = {"limit": 1000} if protocol == "messages" else {}
        client = self._http or httpx.Client(timeout=_TIMEOUT, follow_redirects=False)
        try:
            for _ in range(_MAX_PAGES):
                data = _get(client, url, headers, params, provider.name)
                names.extend(_names(data, windows, metadata))
                # Anthropic pages with has_more/last_id; OpenAI-style lists come whole.
                if not (isinstance(data, dict) and data.get("has_more") and data.get("last_id")):
                    break
                params = {**params, "after_id": data["last_id"]}
            if urlparse(provider.base_url).hostname == _GOOGLE_HOST:
                # Google's OpenAI-compatible list leaves out the limits; its own list has them.
                windows = {**_google_windows(client, provider.base_url, api_key), **windows}
            kinds: dict[str, str] = {}
            if urlparse(provider.base_url).hostname in _SILICONFLOW_HOSTS:
                kinds = _siliconflow_kinds(client, url, headers)
        finally:
            if self._http is None:
                client.close()
        # Preserve provider order; the directory sorts chat models by release date and version.
        kinds = {name: kind for name, kind in ((name, kinds.get(name, model_kind(name))) for name in names) if kind != "other"}
        usable = list(kinds)[:_MAX_MODELS]
        usable_windows = {name: windows[name] for name in usable if name in windows}
        usable_meta: dict[str, ModelMetadata] = {}
        for name in usable:
            extra = metadata.get(name)
            win = usable_windows.get(name)
            combined = merge_metadata(
                ModelMetadata(context_window=win) if win else None,
                extra,
            )
            if not combined.is_empty():
                usable_meta[name] = combined
        return ModelNames(usable, usable_windows, usable_meta, kinds)


def _get(client: httpx.Client, url: str, headers: dict[str, str], params: dict[str, Any], label: str) -> Any:
    try:
        response = client.get(url, headers=headers, params=params, timeout=_TIMEOUT)
    except httpx.HTTPError as exc:
        raise ModelListError(f"Could not reach {label}: {exc}") from exc
    if response.status_code in {401, 403}:
        raise ModelListError(f"{label} refused the key (HTTP {response.status_code})", refused=True)
    if response.status_code >= 400:
        raise ModelListError(f"{label} model list failed (HTTP {response.status_code})")
    try:
        return response.json()
    except json.JSONDecodeError as exc:
        raise ModelListError(f"{label} returned a model list that is not JSON") from exc


def _siliconflow_kinds(client: httpx.Client, url: str, headers: dict[str, str]) -> dict[str, str]:
    """What the models are for; a question that fails leaves it to the names."""
    kinds: dict[str, str] = {}
    for kind, params in _SILICONFLOW_KINDS:
        try:
            found = _names(_get(client, url, headers, params, "SiliconFlow"))
        except ModelListError:
            continue
        # A model of a kind Wright has no word for may still say in its name what it is.
        kinds.update({name: model_kind(name) if kind == "other" and model_kind(name) != "chat" else kind for name in found})
    return kinds


def _google_windows(client: httpx.Client, base_url: str, api_key: str) -> dict[str, int]:
    """inputTokenLimit from Google's own model list; nothing when it cannot be read."""
    parsed = urlparse(base_url)
    url = f"{parsed.scheme}://{parsed.netloc}/v1beta/models"
    params: dict[str, Any] = {"pageSize": 1000}
    windows: dict[str, int] = {}
    for _ in range(_MAX_PAGES):
        try:
            data = _get(client, url, {"x-goog-api-key": api_key}, params, "Google")
        except ModelListError:
            return windows
        _names(data, windows)
        token = data.get("nextPageToken") if isinstance(data, dict) else None
        if not token:
            break
        params = {**params, "pageToken": token}
    return windows


def _window(item: dict[str, Any]) -> int | None:
    for key in _WINDOW_KEYS:
        value = item.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return value
    top_provider = item.get("top_provider")
    if isinstance(top_provider, dict):
        value = top_provider.get("context_length")
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return value
    return None


def _release_date(item: dict[str, Any]) -> str:
    created_at = item.get("created_at")
    if isinstance(created_at, str):
        match = _ISO_DATE_PREFIX.match(created_at.strip())
        if match is not None:
            return match.group(1)
    created = item.get("created")
    if isinstance(created, (int, float)) and not isinstance(created, bool) and created >= _MIN_CREATED_EPOCH:
        try:
            return datetime.fromtimestamp(float(created), tz=timezone.utc).strftime("%Y-%m-%d")
        except (OverflowError, OSError, ValueError):
            return ""
    return ""


def _per_token_to_per_million(raw: Any) -> float | None:
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if value < 0:
        return None
    return round(value * 1_000_000, 6)


def _pricing(item: dict[str, Any]) -> ModelPrice | None:
    pricing = item.get("pricing")
    if not isinstance(pricing, dict):
        return None
    # OpenRouter and compatible gateways report USD per single token as decimal strings.
    inp = _per_token_to_per_million(pricing.get("prompt"))
    out = _per_token_to_per_million(pricing.get("completion"))
    if inp is None or out is None:
        return None
    cache = _per_token_to_per_million(pricing.get("input_cache_read"))
    return ModelPrice(inp, out, cache)


def _capabilities(item: dict[str, Any]) -> tuple[ModelCapability, ...] | None:
    arch = item.get("architecture")
    modalities = (
        arch.get("input_modalities")
        if isinstance(arch, dict) and isinstance(arch.get("input_modalities"), list)
        else item.get("input_modalities")
    )
    params = item.get("supported_parameters")
    # Half an answer would hide what models.dev knows about the other half.
    if not isinstance(modalities, list) or not isinstance(params, list):
        return None
    caps: list[ModelCapability] = []
    if "image" in modalities:
        caps.append("vision")
    if "tools" in params:
        caps.append("tools")
    if "reasoning" in params or "include_reasoning" in params:
        caps.append("reasoning")
    return tuple(caps)


def _efforts(item: dict[str, Any]) -> tuple[tuple[str, ...] | None, str]:
    """The reasoning effort levels of a list row and the default one; None and "" where it does not say."""
    levels = item.get("supported_reasoning_levels")
    if isinstance(levels, list):  # ChatGPT
        names = [level.get("effort") for level in levels if isinstance(level, dict)]
        return known_efforts(names), _level(item.get("default_reasoning_level"))
    effort = item.get("effort")
    if isinstance(effort, dict):  # DeepSeek
        return _known_levels(effort.get("supported_levels")), _level(effort.get("default_level"))
    reasoning = item.get("reasoning")
    if isinstance(reasoning, dict):  # OpenRouter
        default = _level(reasoning.get("default_effort"))
        if reasoning.get("default_enabled") is False:
            default = "none"
        elif not reasoning.get("mandatory") and not reasoning.get("default_enabled"):
            # It tells the level once reasoning is on, but not whether it is on by itself.
            default = ""
        return _known_levels(reasoning.get("supported_efforts")), default
    return None, ""


def _level(value: object) -> str:
    return next(iter(known_efforts([value])), "")


def _known_levels(values: object) -> tuple[str, ...] | None:
    return known_efforts(values) if isinstance(values, list) else None


def _row_metadata(item: dict[str, Any]) -> ModelMetadata | None:
    efforts, default_effort = _efforts(item)
    meta = ModelMetadata(
        context_window=_window(item),
        price=_pricing(item),
        capabilities=_capabilities(item),
        release_date=_release_date(item),
        efforts=efforts,
        default_effort=default_effort,
    )
    return None if meta.is_empty() else meta


def _names(
    data: Any,
    windows: dict[str, int] | None = None,
    metadata: dict[str, ModelMetadata] | None = None,
) -> list[str]:
    if not isinstance(data, dict):
        return []
    rows = data.get("data")
    if not isinstance(rows, list):
        # The ChatGPT backend answers with {"models": [{"slug": ...}]}.
        rows = data.get("models")
    names = []
    for item in rows if isinstance(rows, list) else []:
        if not isinstance(item, dict):
            continue
        if str(item.get("visibility") or "list") not in {"list", ""}:
            continue
        name = str(item.get("id") or item.get("slug") or item.get("name") or "").strip()
        # Google's OpenAI-compatible list names models "models/gemini-...".
        name = name.removeprefix("models/")
        if name:
            names.append(name)
            window = _window(item)
            if window is not None and windows is not None:
                windows[name] = window
            if metadata is not None:
                meta = _row_metadata(item)
                if meta is not None:
                    metadata[name] = meta
    return names


__all__ = ["HttpModelLister"]
