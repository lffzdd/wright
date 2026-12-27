"""The conversation as a file in the format of Claude Code, for hooks that read it.

It is a copy, written only while such hooks run and deleted with the session.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from ...domain.model.session.quotes import for_model


class ClaudeTranscript:
    def __init__(self, path: Path, session_id: str, records: Callable[[], Sequence[Any]]) -> None:
        self.path = path
        self._session_id = session_id
        self._records = records
        self._lock = threading.Lock()
        self._written: list[Any] = []

    def update(self) -> Path:
        """Bring the file up to date. What is already in it is only written again after a change."""
        with self._lock:
            records = list(self._records())
            ids = [record.id for record in records]
            known = len(self._written)
            fresh = known > 0 and ids[:known] == self._written and self.path.is_file()
            if not fresh:
                self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                known = 0
            flags = os.O_WRONLY | os.O_CREAT | (os.O_APPEND if fresh else os.O_TRUNC)
            with os.fdopen(os.open(self.path, flags, 0o600), "w", encoding="utf-8") as file:
                for record in records[known:]:
                    for line in _lines(for_model(record.message)):
                        entry = {"type": line["role"], "message": line, "sessionId": self._session_id, "uuid": f"{record.id}"}
                        # Scripts search for "role":"assistant", so there are no spaces.
                        file.write(json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n")
            self._written = ids
            return self.path

    def delete(self) -> None:
        with self._lock:
            self.path.unlink(missing_ok=True)
            self._written = []


def _lines(message: dict[str, Any]) -> list[dict[str, Any]]:
    role, content = message.get("role"), message.get("content")
    text = content if isinstance(content, str) else "\n".join(
        str(part.get("text") or "") for part in content or () if isinstance(part, dict)
    )
    if role == "assistant":
        # One line for each part, as Claude Code writes them.
        parts = [{"type": "text", "text": text}] if text else []
        for call in message.get("tool_calls") or ():
            function = call.get("function") or {}
            parts.append({"type": "tool_use", "id": call.get("id", ""), "name": function.get("name", ""),
                          "input": _arguments(function.get("arguments"))})
        return [{"role": "assistant", "content": [part]} for part in parts]
    if role == "tool":
        return [{"role": "user", "content": [{"type": "tool_result", "tool_use_id": message.get("tool_call_id", ""), "content": text}]}]
    return [{"role": "user", "content": text}] if role == "user" else []


def _arguments(value: Any) -> Any:
    try:
        return json.loads(value) if isinstance(value, str) else value or {}
    except ValueError:
        return {}


__all__ = ["ClaudeTranscript"]
