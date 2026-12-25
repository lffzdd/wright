"""Read recent hook runs back from the session traces, for the Settings page."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ...domain.policy.memory.secrets import bounded_masked_text

MAX_RUNS = 30
# A trace grows with its session, so only the end of the newest ones is read.
MAX_FILES = 20
TAIL_BYTES = 512 * 1024


def recent_hook_runs(directory: Path, limit: int = MAX_RUNS) -> list[dict[str, Any]]:
    """The newest runs in ``directory``, newest first. A trace that cannot be read is skipped."""
    runs: list[dict[str, Any]] = []
    for changed, path in _newest(directory):
        # Everything in this file, and in the older ones after it, happened before the runs already found.
        if len(runs) >= limit and changed < runs[limit - 1]["time"]:
            break
        runs = sorted([*runs, *_runs_in(path)], key=lambda run: run["time"], reverse=True)[:limit]
    return runs


def _newest(directory: Path) -> list[tuple[float, Path]]:
    found = []
    try:
        for path in directory.glob("*.jsonl"):
            found.append((path.stat().st_mtime, path))
    except OSError:
        pass
    return sorted(found, reverse=True)[:MAX_FILES]


def _runs_in(path: Path) -> list[dict[str, Any]]:
    """Newest first, so that sorting by time keeps that order for runs of the same moment."""
    try:
        with path.open("rb") as handle:
            size = handle.seek(0, 2)
            handle.seek(max(0, size - TAIL_BYTES))
            lines = handle.read(TAIL_BYTES).split(b"\n")
    except OSError:
        return []
    if size > TAIL_BYTES:
        lines = lines[1:]  # cut in the middle
    runs = []
    for line in lines:
        if b'"hook_result"' not in line and b'"hook_error"' not in line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue  # a line a crash left unfinished
        run = _run(row) if isinstance(row, dict) else None
        if run is not None:
            runs.append(run)
    return runs[::-1]


def _run(row: dict[str, Any]) -> dict[str, Any] | None:
    kind, payload, when = row.get("event"), row.get("payload"), row.get("timestamp")
    if kind not in {"hook_result", "hook_error"} or not isinstance(payload, dict):
        return None
    if not isinstance(when, (int, float)):
        return None
    event = bounded_masked_text(payload.get("source_event"), 40)
    detail = str(payload.get("error" if kind == "hook_error" else "reason") or "").removeprefix("HookExecutionError: ")
    duration = payload.get("duration_ms")
    if kind == "hook_error":
        # Only the gate before a tool call fails closed; elsewhere the work went on.
        result = "failed_blocked" if payload.get("blocked", event == "pre_tool_use") else "failed"
    elif payload.get("decision") == "deny":
        result = "denied"
    else:
        result = "changed" if payload.get("updated_input") is not None else "allowed"
    return {
        "id": str(row.get("event_id") or ""),
        "time": when,
        "event": event,
        "hook": bounded_masked_text(payload.get("hook"), 100),
        "result": result,
        # Traces written before durations were recorded have none.
        "duration_ms": duration if isinstance(duration, int) else None,
        "detail": bounded_masked_text(detail, 300),
    }


__all__ = ["recent_hook_runs"]
