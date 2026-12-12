"""Model requests of one session, one JSONL file, each stored as a change on the last.

A request mostly repeats the one before it with a few messages added, so a
line keeps only how many leading entries it shares with the previous request
and the entries after them. Tool lists are stored once per distinct list.
Reading replays the file from the top.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from ...core.logger import get_logger

logger = get_logger(__name__)


def _key(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


class FileRequestLog:
    """Thread-safe append-only request log for one session."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        # What this process last wrote for each agent; a new process starts with a full request.
        # Agents differ by ``agent_task_id`` ("" for the main one), so a subagent's requests
        # between the main agent's do not make the next main request be written in full.
        self._last_entries: dict[str, list[str]] = {}
        self._known_tools: set[str] = set()

    def record(self, request: dict[str, Any]) -> str:
        request_id = f"req_{uuid4().hex[:16]}"
        entries = list(request.get("entries") or ())
        tools = list(request.get("tools") or ())
        keys = [_key(entry) for entry in entries]
        tools_hash = hashlib.sha256(_key(tools).encode("utf-8")).hexdigest()[:16]
        lane = str(request.get("agent_task_id") or "")
        with self._lock:
            keep = 0
            for old, new in zip(self._last_entries.get(lane, []), keys, strict=False):
                if old != new:
                    break
                keep += 1
            line: dict[str, Any] = {
                "kind": "request",
                "id": request_id,
                "at": time.time(),
                **{name: value for name, value in request.items() if name not in {"entries", "tools"}},
                "keep": keep,
                "append": entries[keep:],
                "tools_hash": tools_hash,
            }
            if tools_hash not in self._known_tools:
                line["tools"] = tools
            self._append(line)
            self._last_entries[lane] = keys
            self._known_tools.add(tools_hash)
        return request_id

    def finish(self, request_id: str, response: dict[str, Any]) -> None:
        with self._lock:
            self._append({"kind": "response", "id": request_id, "at": time.time(), **response})

    def read(self, request_id: str) -> dict[str, Any] | None:
        if not self.path.is_file():
            return None
        lanes: dict[str, list[Any]] = {}
        tools: dict[str, list[Any]] = {}
        found: dict[str, Any] | None = None
        with self._lock, self.path.open(encoding="utf-8") as handle:
            for raw in handle:
                try:
                    line = json.loads(raw)
                except json.JSONDecodeError:
                    # A crash can leave half a line; the requests after it still read.
                    lanes = {}
                    continue
                if line.get("kind") == "response":
                    if found is not None and line.get("id") == request_id:
                        found["response"] = {k: v for k, v in line.items() if k not in {"kind", "id"}}
                        return found
                    continue
                if line.get("kind") != "request":
                    continue
                lane = str(line.get("agent_task_id") or "")
                entries = lanes.get(lane, [])[: int(line.get("keep") or 0)] + list(line.get("append") or ())
                lanes[lane] = entries
                if "tools" in line:
                    tools[str(line.get("tools_hash"))] = list(line["tools"])
                if line.get("id") == request_id:
                    found = {
                        **{k: v for k, v in line.items() if k not in {"kind", "keep", "append", "tools", "tools_hash"}},
                        "entries": list(entries),
                        "tools": tools.get(str(line.get("tools_hash")), []),
                    }
        return found

    def _append(self, line: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")


def prune_request_logs(directory: Path, days: int) -> None:
    """Delete session request logs not written to in ``days`` days."""
    if not directory.is_dir():
        return
    cutoff = time.time() - days * 86_400
    for path in directory.glob("*.jsonl"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except OSError:
            logger.info("request_log prune failed path=%s", path)


__all__ = ["FileRequestLog", "prune_request_logs"]
