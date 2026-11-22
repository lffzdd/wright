"""Fetch the models an endpoint offers from its ``/models`` route."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from ...domain.gateway.provider_config import ModelListError
from ...domain.model.llm.providers import ProviderSpec

_TIMEOUT = 15.0
_MAX_MODELS = 2_000
_MAX_PAGES = 20
# Models a coding agent cannot talk to: embeddings, speech, images, moderation.
_NOT_CHAT = re.compile(
    r"(embed|whisper|tts|transcribe|dall-e|gpt-image|imagen|moderation|rerank|realtime|audio|search-preview|veo|sora)",
    re.IGNORECASE,
)


class HttpModelLister:
    def __init__(self, http: httpx.Client | None = None) -> None:
        self._http = http

    def list_models(self, provider: ProviderSpec, *, api_key: str, protocol: str) -> tuple[str, ...]:
        if not provider.base_url:
            raise ModelListError(f"{provider.name} has no endpoint")
        url = provider.base_url.rstrip("/") + "/models"
        if protocol == "messages":
            headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
        else:
            headers = {"Authorization": f"Bearer {api_key}"}
        names: list[str] = []
        params: dict[str, Any] = {"limit": 1000} if protocol == "messages" else {}
        client = self._http or httpx.Client(timeout=_TIMEOUT, follow_redirects=False)
        try:
            for _ in range(_MAX_PAGES):
                data = _get(client, url, headers, params, provider.name)
                names.extend(_names(data))
                # Anthropic pages with has_more/last_id; OpenAI-style lists come whole.
                if not (isinstance(data, dict) and data.get("has_more") and data.get("last_id")):
                    break
                params = {**params, "after_id": data["last_id"]}
        finally:
            if self._http is None:
                client.close()
        chat = [name for name in dict.fromkeys(names) if not _NOT_CHAT.search(name)]
        return tuple(sorted(chat)[:_MAX_MODELS])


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


def _names(data: Any) -> list[str]:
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
    return names


__all__ = ["HttpModelLister"]
