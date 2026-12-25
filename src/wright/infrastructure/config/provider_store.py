"""``~/.wright/providers.json``: the user's model providers, keyed by id."""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ...core.file_lock import FileLock
from ...core.json_file import replace_text
from ...core.paths import wright_home
from ...domain.model.llm.providers import ProviderConfigError

_LOCK = threading.RLock()


class JsonProviderConfigStore:
    def __init__(self, home: Path | None = None) -> None:
        self._home = home

    def path(self) -> Path:
        return (self._home or wright_home()) / "providers.json"

    def read(self) -> Mapping[str, Any]:
        target = self.path()
        if not target.is_file():
            return {}
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProviderConfigError(f"Could not read {target}: {exc}") from exc
        providers = data.get("providers", {}) if isinstance(data, dict) else None
        if not isinstance(providers, dict):
            raise ProviderConfigError(f"{target}: providers must be an object keyed by provider id")
        return providers

    def write(self, entries: Mapping[str, Any]) -> None:
        target = self.path()
        target.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK, FileLock(target.with_name(f"{target.name}.lock")):
            text = json.dumps({"providers": dict(entries)}, ensure_ascii=False, indent=2) + "\n"
            replace_text(target, text, mode=0o600)


__all__ = ["JsonProviderConfigStore"]
