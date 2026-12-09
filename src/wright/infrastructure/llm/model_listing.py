"""Fetch the models an endpoint offers from its ``/models`` route."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlparse

import httpx

from ...domain.gateway.provider_config import ModelListError
from ...domain.model.llm.providers import ModelNames, ProviderSpec, model_kind

_TIMEOUT = 15.0
_MAX_MODELS = 2_000
_MAX_PAGES = 20
# Fields an endpoint may use for a model's context window, by provider family.
_WINDOW_KEYS = ("context_length", "context_window", "max_context_length", "max_input_tokens", "inputTokenLimit")
_GOOGLE_HOST = "generativelanguage.googleapis.com"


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
        params: dict[str, Any] = {"limit": 1000} if protocol == "messages" else {}
        client = self._http or httpx.Client(timeout=_TIMEOUT, follow_redirects=False)
        try:
            for _ in range(_MAX_PAGES):
                data = _get(client, url, headers, params, provider.name)
                names.extend(_names(data, windows))
                # Anthropic pages with has_more/last_id; OpenAI-style lists come whole.
                if not (isinstance(data, dict) and data.get("has_more") and data.get("last_id")):
                    break
                params = {**params, "after_id": data["last_id"]}
            if urlparse(provider.base_url).hostname == _GOOGLE_HOST:
                # Google's OpenAI-compatible list leaves out the limits; its own list has them.
                windows = {**_google_windows(client, provider.base_url, api_key), **windows}
        finally:
            if self._http is None:
                client.close()
        # Chat, embedding and rerank models; the caller sorts them by kind.
        usable = sorted(name for name in dict.fromkeys(names) if model_kind(name) != "other")[:_MAX_MODELS]
        return ModelNames(usable, {name: windows[name] for name in usable if name in windows})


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


def _window(item: dict) -> int | None:
    for key in _WINDOW_KEYS:
        value = item.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return value
    return None


def _names(data: Any, windows: dict[str, int] | None = None) -> list[str]:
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
    return names


__all__ = ["HttpModelLister"]
