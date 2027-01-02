"""Persist ledger entries in a JSON file."""

from __future__ import annotations

import json
import threading
from pathlib import Path

from .models import Entry

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "entries.json"


class Store:
    def __init__(self, path: Path = DEFAULT_PATH) -> None:
        self.path = path
        self._lock = threading.Lock()

    def list(self) -> list[Entry]:
        if not self.path.exists():
            return []
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        return [Entry.from_dict(item) for item in raw]

    def add(self, data: dict) -> Entry:
        with self._lock:
            entries = self.list()
            next_id = max((e.id for e in entries), default=0) + 1
            entry = Entry.from_dict({**data, "id": next_id})
            entries.append(entry)
            self._write(entries)
            return entry

    def delete(self, entry_id: int) -> bool:
        with self._lock:
            entries = self.list()
            kept = [e for e in entries if e.id != entry_id]
            if len(kept) == len(entries):
                return False
            self._write(kept)
            return True

    def _write(self, entries: list[Entry]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps([e.to_dict() for e in entries], ensure_ascii=False, indent=2)
        self.path.write_text(text + "\n", encoding="utf-8")
