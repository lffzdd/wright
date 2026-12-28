"""Model lists last fetched from each provider, under ``~/.wright/cache/models/``."""

from __future__ import annotations

import json
import re
from pathlib import Path

from ...core.json_file import replace_text
from ...core.paths import wright_home
from ...domain.model.llm.providers import ListedModels
from .model_metadata_cache import decode_metadata_map, encode_metadata_map

_SAFE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")


class JsonModelListCache:
    def __init__(self, home: Path | None = None) -> None:
        self._home = home

    def _path(self, provider_id: str) -> Path | None:
        if not _SAFE.match(provider_id):
            return None
        return (self._home or wright_home()) / "cache" / "models" / f"{provider_id}.json"

    def load(self, provider_id: str) -> ListedModels | None:
        path = self._path(provider_id)
        if path is None or not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            raw_meta = data.get("metadata")
            metadata = decode_metadata_map(raw_meta) if isinstance(raw_meta, dict) else {}
            return ListedModels(
                _names(data, "models"),
                float(data.get("fetched_at") or 0),
                str(data.get("error") or ""),
                str(data.get("credential") or ""),
                data.get("refused") is True,
                embedding=_names(data, "embedding"),
                rerank=_names(data, "rerank"),
                context_windows=_windows(data),
                metadata=metadata,
                image=_names(data, "image"),
                transcription=_names(data, "transcription"),
                speech=_names(data, "speech"),
            )
        except (OSError, UnicodeDecodeError, ValueError, TypeError, AttributeError):
            # A cache is only a cache: an unreadable one is the same as none.
            return None

    def save(self, provider_id: str, listed: ListedModels) -> None:
        path = self._path(provider_id)
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = listed.as_dict()
        if listed.metadata:
            payload["metadata"] = encode_metadata_map(listed.metadata)
        replace_text(path, json.dumps(payload, ensure_ascii=False) + "\n", mode=0o600)

    def clear(self, provider_id: str) -> None:
        path = self._path(provider_id)
        if path is not None:
            path.unlink(missing_ok=True)


def _windows(data: dict) -> dict[str, int]:
    found = data.get("context_windows")
    if not isinstance(found, dict):
        return {}
    return {
        str(name): tokens for name, tokens in found.items()
        if isinstance(tokens, int) and not isinstance(tokens, bool) and tokens > 0
    }


def _names(data: dict, key: str) -> tuple[str, ...]:
    return tuple(str(item) for item in data.get(key) or [] if str(item).strip())


__all__ = ["JsonModelListCache"]
