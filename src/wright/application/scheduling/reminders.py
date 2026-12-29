"""Tell the person what they wanted to be reminded of. No model is asked, and no conversation keeps it."""

from __future__ import annotations

from datetime import datetime

from ...domain.gateway.scheduling import ReminderSource
from ...domain.model.scheduling import JobRun
from ..session_runtime.publisher import EventPublisher


def deliver_reminders(source: ReminderSource, publisher: EventPublisher) -> None:
    """Every due reminder of the project once, to whichever of its sessions someone looks at."""
    if source.closed or not publisher.has_notice_viewer:
        return
    waiting = source.take_reminders()
    while waiting:
        run = waiting[0]
        try:
            publisher.publish("system.notice", {
                "kind": "reminder_due", "text": reminder_text(run), "schedule_id": run.job_id, "run_id": run.id,
            }, require_viewer=True)
        except Exception:
            for left in waiting:
                source.return_reminder(left.id)
            raise
        waiting.pop(0)


def reminder_text(run: JobRun, now: datetime | None = None) -> str:
    due = datetime.fromtimestamp(run.scheduled_for)
    today = (now or datetime.now()).date()
    when = f"{due:%H:%M}" if due.date() == today else f"{due:%Y-%m-%d %H:%M}"
    said = "".join(char if char.isprintable() else " " for char in run.prompt)
    return f"⏰ {when} · {said}"


__all__ = ["deliver_reminders", "reminder_text"]
