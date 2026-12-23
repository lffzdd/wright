"""One file per project with what the person typed in its terminals."""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

from ...core.file_lock import FileLock
from ...core.logger import get_logger
from ...domain.gateway.prompt_history import PastPrompt

logger = get_logger(__name__)

_KEPT = 1000
_TRIMMED_AT = 2 * _KEPT
# A longer text is pasted material, which is in the session itself.
_LONGEST = 50_000
_writing = threading.Lock()


class PromptHistoryFile:
    def __init__(self, path: Path) -> None:
        self.path = path

    def add(self, text: str) -> None:
        text = text.strip()
        if not text or len(text) > _LONGEST:
            return
        entry = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "text": text}
        line = json.dumps(entry) + "\n"
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with _writing, FileLock(self.path.with_suffix(".lock")):
                lines = self._lines()
                if len(lines) >= _TRIMMED_AT:
                    self._replace([*lines[-_KEPT:], line])
                    return
                # A line that a crash cut short must not swallow this one.
                gap = "\n" if lines and not lines[-1].endswith("\n") else ""
                descriptor = os.open(self.path, os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
                with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                    handle.write(gap + line)
        except OSError as exc:
            logger.warning("prompt history not written: %s", exc)

    def entries(self) -> list[PastPrompt]:
        try:
            lines = self._lines()
        except OSError as exc:
            logger.warning("prompt history not read: %s", exc)
            return []
        latest: dict[str, PastPrompt] = {}
        for line in lines:
            try:
                entry = json.loads(line)
                text = entry["text"]
            except (ValueError, TypeError, KeyError):
                continue
            if isinstance(text, str) and text:
                latest.pop(text, None)
                latest[text] = PastPrompt(text, str(entry.get("at") or ""))
        return list(latest.values())

    def _lines(self) -> list[str]:
        try:
            return self.path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
        except FileNotFoundError:
            return []

    def _replace(self, lines: list[str]) -> None:
        temporary = self.path.with_suffix(".tmp")
        descriptor = os.open(temporary, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.writelines(line if line.endswith("\n") else f"{line}\n" for line in lines)
        os.replace(temporary, self.path)
