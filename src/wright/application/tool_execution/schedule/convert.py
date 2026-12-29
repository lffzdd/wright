"""Map job records to the public schedule tool shape.

Tool names, ``schedule_id``, ``run_id``, and ``automation_name`` stay as the
model already sees them. Scheduling code itself uses job definitions and runs.
"""

from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Any

from ....domain.gateway.scheduling import SchedulingError
from ....domain.model.execution import (
    ExecutionKindMismatch,
    ExecutionNotFound,
)
from ....domain.model.scheduling import JobDefinition, JobRun, TriggerSpec, ends_at
from ....domain.model.scheduling.cron import parse_cron
from ....domain.model.tool_runtime import ToolRuntime

# A time that was meant as now.
_PAST_SECONDS = 60


def scheduling(runtime: ToolRuntime):
    operations = runtime.capabilities.scheduling if runtime.capabilities else None
    if operations is None:
        raise RuntimeError("schedule tools require scheduling operations")
    return operations


def schedule_view(record: JobDefinition, *, summary: bool = False) -> dict[str, Any]:
    row = record.to_dict()
    row["schedule_id"] = row.pop("id")
    # The model has no clock: it needs these to tell when that is, and whether it meant that.
    row["local_time_now"] = _with_weekday(time.time())
    if record.next_run_at is not None:
        row["next_run_local"] = _with_weekday(record.next_run_at)
    if (end := ends_at(record)) is not None:
        row["ends_local"] = local_time(end)
    if summary:
        row["prompt"] = record.prompt[:500]
        row.pop("trigger_state", None)
    return row


def run_view(record: JobRun, *, summary: bool = False) -> dict[str, Any]:
    """Expose the store's native run status. Do not flatten it to pending."""
    if record.status == "unknown":
        outcome = "unconfirmed"
    elif record.terminal:
        outcome = record.status
    else:
        outcome = "waiting"
    text = 500 if summary else 8_000
    view: dict[str, Any] = {
        "run_id": record.id,
        "schedule_id": record.job_id,
        "automation_name": record.job_name,
        "status": record.status,
        "terminal": record.terminal,
        "outcome": outcome,
        "prompt": record.prompt[:text],
        "trigger_type": record.trigger_type,
        "result": record.result[:text],
        "error": record.error[:text],
        "cancel_requested": record.cancel_requested,
        "cancel_reason": record.cancel_reason[:text],
        "attempt": record.attempt,
        "max_retries": record.max_retries,
        "created_at": record.created_at,
        "started_at": record.started_at,
        "ended_at": record.ended_at,
    }
    if summary:
        view["trigger_payload"] = {"preview": str(record.trigger_payload)[:1_000]}
    else:
        view["trigger_payload"] = dict(record.trigger_payload)
    if record.status == "unknown":
        view["note"] = (
            "Status cannot be confirmed. This is not a successful completion."
        )
    return view


def run_failure(exc: Exception, *, run_id: str):
    from ....domain.model.tool import ToolResult

    if isinstance(exc, ExecutionKindMismatch):
        return ToolResult.fail(str(exc))
    if isinstance(exc, ExecutionNotFound):
        return ToolResult.fail(f"Unknown run_id: {run_id}")
    return ToolResult.fail(str(exc))


TOOL_FAILURES = (
    RuntimeError,
    ValueError,
    SchedulingError,
    ExecutionKindMismatch,
    ExecutionNotFound,
)


def _local_epoch(value: float | str) -> float:
    if not isinstance(value, str):
        return float(value)
    try:
        # Python 3.10 does not read the Z of UTC.
        return datetime.fromisoformat(re.sub(r"[zZ]$", "+00:00", value.strip())).timestamp()
    except ValueError as exc:
        raise ValueError(f"run_at {value!r} is not a time like 2026-05-01T09:00") from exc


def _refuse_past(run_at: float, now: float) -> float:
    """The model cannot see the clock, and a time that has passed would be due at once."""
    if run_at < now - _PAST_SECONDS:
        raise ValueError(
            f"Nothing saved: {local_time(run_at)} has already passed (it is now {local_time(now)}, "
            f"{datetime.fromtimestamp(now):%A}). Ask the user which later time they mean."
        )
    return run_at


def local_time(epoch: float) -> str:
    # By way of UTC: Windows cannot tell the offset of a plain local time near 1970.
    return datetime.fromtimestamp(epoch, timezone.utc).astimezone().isoformat(timespec="seconds")


def _with_weekday(epoch: float) -> str:
    return f"{local_time(epoch)} {datetime.fromtimestamp(epoch):%A}"


def parse_trigger(arguments: dict[str, Any]) -> TriggerSpec:
    value = arguments["trigger"]
    trigger_type = value["type"]
    now = time.time()
    if trigger_type == "once":
        if "run_at" in value:
            run_at = _refuse_past(_local_epoch(value["run_at"]), now)
        elif "cron" in value:
            # The next match, so that the date of a weekday is worked out here and not by the model.
            run_at = parse_cron(str(value["cron"])).next_after(now)
            if run_at is None:
                raise ValueError(f"cron: no date ever matches {value['cron']!r}")
        else:
            run_at = now + float(value.get("delay_seconds", 0))
        return TriggerSpec(type="once", run_at=run_at)
    if trigger_type == "interval":
        if "every_seconds" not in value:
            raise ValueError("interval trigger requires every_seconds")
        return TriggerSpec(
            type="interval",
            every_seconds=float(value["every_seconds"]),
            start_at=now + float(value.get("start_in_seconds", value["every_seconds"])),
        )
    if trigger_type == "cron":
        if "cron" not in value:
            raise ValueError("cron trigger requires cron")
        return TriggerSpec.from_dict({"type": "cron", "cron": value["cron"]})
    if trigger_type == "file_change":
        if "path" not in value:
            raise ValueError("file_change trigger requires path")
        return TriggerSpec(type="file_change", path=str(value["path"]))
    if trigger_type == "web_change":
        if "url" not in value or "every_seconds" not in value:
            raise ValueError("web_change trigger requires url and every_seconds")
        return TriggerSpec(
            type="web_change",
            url=str(value["url"]),
            every_seconds=float(value["every_seconds"]),
        )
    if trigger_type == "event":
        if "event_name" not in value:
            raise ValueError("event trigger requires event_name")
        return TriggerSpec(type="event", event_name=str(value["event_name"]))
    raise ValueError(f"unsupported trigger type: {trigger_type}")


# What each type needs is told by parse_trigger when it is missing.
TRIGGER_SCHEMA = {
    "type": "object",
    "properties": {
        "type": {
            "type": "string",
            "enum": [
                "once", "interval", "cron", "file_change", "web_change", "event"
            ],
            "description": "once for \"remind me at X\" or \"on Sunday, do Y\": it runs one time and is done. interval and cron "
            "repeat until cancelled, only for \"every\", \"each\", \"daily\", \"weekdays\" (每天, 每周日)",
        },
        "delay_seconds": {
            "type": "number", "minimum": 0,
            "description": "for once, counted from now, such as 1800 for \"in half an hour\"; you cannot see the clock",
        },
        "run_at": {
            "type": ["string", "number"], "minimum": 0,
            "description": "local time such as 2026-05-01T09:00, or epoch seconds",
        },
        "every_seconds": {"type": "number", "minimum": 1},
        "start_in_seconds": {"type": "number", "minimum": 0},
        "cron": {
            "type": "string", "minLength": 9, "maxLength": 200,
            "description": "minute hour day-of-month month day-of-week, in the local time of this computer; "
            "'0 9 * * 1-5' is 09:00 on weekdays. With once it runs at the next match only: '0 14 * * 4' is this coming "
            "Thursday at 14:00",
        },
        "path": {"type": "string", "minLength": 1, "maxLength": 2_000},
        "url": {"type": "string", "minLength": 1, "maxLength": 2_000},
        "event_name": {"type": "string", "minLength": 1, "maxLength": 200},
    },
    "required": ["type"],
    "additionalProperties": False,
}
