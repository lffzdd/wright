"""Job definitions, triggers, and one persisted job run.

``to_dict`` keeps the keys already stored and returned by the Web API.
The tool adapter maps those records onto ``schedule_id`` and ``run_id``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlparse

from .cron import parse_cron

TriggerType = Literal[
    "once", "interval", "cron", "file_change", "web_change", "event"
]
# What happens when a job is due: only tell the person, go on in the conversation that defined it,
# or work in a new conversation each time.
JobAction = Literal["notify", "here", "new"]
JobStatus = Literal["active", "paused", "completed", "cancelled"]
RecoveryPolicy = Literal["manual", "retry"]
JobRunStatus = Literal[
    "queued", "dispatched", "running", "waiting_retry", "completed", "failed",
    "cancelled", "unknown",
]
TERMINAL_JOB_RUN_STATUSES = frozenset({
    "completed", "failed", "cancelled", "unknown"
})


@dataclass(frozen=True)
class TriggerSpec:
    type: TriggerType
    run_at: float | None = None
    every_seconds: float | None = None
    start_at: float | None = None
    path: str = ""
    url: str = ""
    event_name: str = ""
    # Five cron fields, read in the clock of the computer that runs the job.
    cron: str = ""

    def __post_init__(self) -> None:
        if self.type == "once":
            _positive_number(self.run_at, "once.run_at", allow_zero=True)
        elif self.type == "interval":
            _positive_number(self.every_seconds, "interval.every_seconds")
            if self.start_at is not None:
                _positive_number(self.start_at, "interval.start_at", allow_zero=True)
        elif self.type == "cron":
            if parse_cron(self.cron).next_after(1_000_000_000) is None:
                raise ValueError(f"cron: no date ever matches {self.cron!r}")
        elif self.type == "file_change":
            if not self.path.strip() or len(self.path) > 2_000:
                raise ValueError("file_change.path must be a non-empty path")
        elif self.type == "web_change":
            if not self.url.strip() or len(self.url) > 2_000:
                raise ValueError("web_change.url must be a non-empty URL")
            parsed = urlparse(self.url)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
            ):
                raise ValueError(
                    "web_change.url must be an HTTP(S) URL without credentials"
                )
            _positive_number(self.every_seconds, "web_change.every_seconds")
        elif self.type == "event":
            if not self.event_name.strip() or len(self.event_name) > 200:
                raise ValueError("event.event_name must be non-empty and <= 200 chars")
        else:
            raise ValueError(f"unsupported trigger type: {self.type}")

    def to_dict(self) -> dict[str, Any]:
        value: dict[str, Any] = {"type": self.type}
        if self.type == "once":
            value["run_at"] = self.run_at
        elif self.type == "interval":
            value["every_seconds"] = self.every_seconds
            if self.start_at is not None:
                value["start_at"] = self.start_at
        elif self.type == "cron":
            value["cron"] = self.cron
        elif self.type == "file_change":
            value["path"] = self.path
        elif self.type == "web_change":
            value["url"] = self.url
            value["every_seconds"] = self.every_seconds
        else:
            value["event_name"] = self.event_name
        return value

    @classmethod
    def from_dict(cls, value: Any) -> TriggerSpec:
        if not isinstance(value, dict):
            raise TypeError("trigger must be an object")
        trigger_type = value.get("type")
        if trigger_type not in {
            "once", "interval", "cron", "file_change", "web_change", "event"
        }:
            raise ValueError(f"unsupported trigger type: {trigger_type}")
        return cls(
            type=trigger_type,
            run_at=_optional_float(value.get("run_at")),
            every_seconds=_optional_float(value.get("every_seconds")),
            start_at=_optional_float(value.get("start_at")),
            path=str(value.get("path") or ""),
            url=str(value.get("url") or ""),
            event_name=str(value.get("event_name") or ""),
            cron=" ".join(str(value.get("cron") or "").split()),
        )


@dataclass(frozen=True)
class JobDefinition:
    id: str
    session_id: str
    name: str
    prompt: str
    trigger: TriggerSpec
    status: JobStatus
    recovery_policy: RecoveryPolicy
    max_retries: int
    retry_delay_seconds: float
    created_at: float
    updated_at: float
    next_run_at: float | None = None
    last_run_at: float | None = None
    trigger_state: dict[str, Any] = field(default_factory=dict)
    run_config: dict[str, Any] = field(default_factory=dict)
    # Where its runs work. Empty in definitions of older versions.
    workspace_dir: str = ""
    action: JobAction = "new"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "session_id": self.session_id,
            "action": self.action,
            "workspace_dir": self.workspace_dir,
            "name": self.name,
            "prompt": self.prompt,
            "trigger": self.trigger.to_dict(),
            "status": self.status,
            "recovery_policy": self.recovery_policy,
            "max_retries": self.max_retries,
            "retry_delay_seconds": self.retry_delay_seconds,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "next_run_at": self.next_run_at,
            "last_run_at": self.last_run_at,
            "trigger_state": dict(self.trigger_state),
            "run_config": dict(self.run_config),
        }


@dataclass(frozen=True)
class JobRun:
    id: str
    job_id: str
    session_id: str
    job_name: str
    prompt: str
    trigger_type: TriggerType
    trigger_payload: dict[str, Any]
    status: JobRunStatus
    attempt: int
    max_retries: int
    scheduled_for: float
    created_at: float
    started_at: float | None = None
    ended_at: float | None = None
    result: str = ""
    error: str = ""
    cancel_requested: bool = False
    cancel_reason: str = ""
    root_turn_id: str = ""
    occurrence_key: str = ""
    owner_id: str = ""
    run_config: dict[str, Any] = field(default_factory=dict)
    action: JobAction = "new"

    @property
    def terminal(self) -> bool:
        return self.status in TERMINAL_JOB_RUN_STATUSES

    def to_dict(self) -> dict[str, Any]:
        # ``automation_id`` and ``automation_name`` are the stored and Web API
        # names. Callers inside scheduling use ``job_id`` and ``job_name``.
        return {
            "id": self.id,
            "automation_id": self.job_id,
            "session_id": self.session_id,
            "automation_name": self.job_name,
            "action": self.action,
            "prompt": self.prompt,
            "trigger_type": self.trigger_type,
            "trigger_payload": dict(self.trigger_payload),
            "status": self.status,
            "attempt": self.attempt,
            "max_retries": self.max_retries,
            "scheduled_for": self.scheduled_for,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "result": self.result,
            "error": self.error,
            "cancel_requested": self.cancel_requested,
            "cancel_reason": self.cancel_reason,
            "root_turn_id": self.root_turn_id,
            "occurrence_key": self.occurrence_key,
            "owner_id": self.owner_id,
            "run_config": dict(self.run_config),
        }


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("trigger time values must be numbers")
    return float(value)


def _positive_number(
    value: float | None,
    name: str,
    *,
    allow_zero: bool = False,
) -> None:
    if (
        value is None
        or not math.isfinite(value)
        or value < 0
        or (not allow_zero and value == 0)
    ):
        comparator = ">= 0" if allow_zero else "> 0"
        raise ValueError(f"{name} must be {comparator}")
