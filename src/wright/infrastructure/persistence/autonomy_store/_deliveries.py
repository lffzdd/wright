"""Runs that no scheduler host works on: a reminder is told, and a conversation goes on with its own."""

from __future__ import annotations

import time

from ....domain.model.scheduling import JobDefinition, JobRun
from ._base import _StoreBase
from ._helpers import _dump

# How long one that a terminal showed is still news for a phone.
_JUST_SHOWN_SECONDS = 120


class _DeliveriesMixin(_StoreBase):
    # Reminders ----------------------------------------------------------

    def take_reminders(self, *, now: float | None = None) -> list[JobRun]:
        """The due reminders of the project. Each is given out once, whoever asks first."""
        now = time.time() if now is None else float(now)
        waiting = """SELECT r.id FROM durable_runs r JOIN automations a ON a.id = r.automation_id
                     WHERE a.action = 'notify' AND r.status = 'queued' AND r.scheduled_for <= ?
                     ORDER BY r.scheduled_for LIMIT 20"""
        with self._read():
            if self._conn.execute(waiting, (now,)).fetchone() is None:
                return []
        with self._write():
            taken = [str(row["id"]) for row in self._conn.execute(waiting, (now,)).fetchall()]
            for run_id in taken:
                self._conn.execute(
                    """UPDATE durable_runs SET status = 'completed', attempt = 1, started_at = ?, ended_at = ?
                       WHERE id = ?""",
                    (now, now, run_id),
                )
        return [self.get_run(run_id) for run_id in taken]

    def return_reminder(self, run_id: str) -> None:
        """Nobody was told after all, so it stays due."""
        with self._write():
            self._conn.execute(
                """UPDATE durable_runs SET status = 'queued', attempt = 0, started_at = NULL, ended_at = NULL
                   WHERE id = ? AND status = 'completed'""",
                (run_id,),
            )

    def waiting_reminders(self, *, now: float | None = None) -> list[JobRun]:
        """The due reminders of the project that nobody has answered yet, the oldest first. They stay due."""
        with self._read():
            rows = self._conn.execute(
                """SELECT r.id FROM durable_runs r JOIN automations a ON a.id = r.automation_id
                   WHERE a.action = 'notify' AND r.status = 'queued' AND r.scheduled_for <= ?
                   ORDER BY r.scheduled_for LIMIT 20""",
                (time.time() if now is None else float(now),),
            ).fetchall()
        return [self.get_run(str(row["id"])) for row in rows]

    def announce_reminders(self, channel: str, *, now: float | None = None) -> list[JobRun]:
        """Those that ``channel`` was not given yet. It gets each once, also after a restart."""
        now = time.time() if now is None else float(now)
        with self._read():
            rows = self._conn.execute(
                """SELECT r.id FROM durable_runs r JOIN automations a ON a.id = r.automation_id
                   WHERE a.action = 'notify' AND r.scheduled_for <= ?
                     AND (r.status = 'queued' OR (r.status = 'completed' AND r.ended_at >= ?))
                   ORDER BY r.scheduled_for LIMIT 20""",
                (now, now - _JUST_SHOWN_SECONDS),
            ).fetchall()
        new = []
        for run in (self.get_run(str(row["id"])) for row in rows):
            told = list(run.trigger_payload.get("told") or [])
            if channel in told or run.trigger_payload.get("answered"):
                continue
            with self._write():
                self._conn.execute(
                    "UPDATE durable_runs SET trigger_payload_json = ? WHERE id = ?",
                    (_dump({**run.trigger_payload, "told": [*told, channel]}), run.id),
                )
            new.append(run)
        return new

    def answer_reminder(self, run_id: str, *, again_at: float | None = None, now: float | None = None) -> bool:
        """The person knows, or wants to hear of it again at ``again_at``. False when it was answered before."""
        now = time.time() if now is None else float(now)
        payload = {key: value for key, value in self.get_run(run_id).trigger_payload.items() if key != "told"}
        only = "id = ? AND status = 'queued' AND automation_id IN (SELECT id FROM automations WHERE action = 'notify')"
        with self._write():
            if again_at is not None:
                return self._conn.execute(
                    f"UPDATE durable_runs SET scheduled_for = ?, trigger_payload_json = ? WHERE {only}",
                    (float(again_at), _dump(payload), run_id),
                ).rowcount > 0
            return self._conn.execute(
                f"""UPDATE durable_runs SET status = 'completed', attempt = 1, started_at = ?, ended_at = ?,
                    trigger_payload_json = ? WHERE {only}""",
                (now, now, _dump({**payload, "answered": True}), run_id),
            ).rowcount > 0

    def _renew_reminder_locked(self, job_id: str, due: float) -> None:
        """One nobody answered is told again when its next time comes, instead of a second beside it."""
        self._conn.execute(
            """UPDATE durable_runs SET scheduled_for = ?, trigger_payload_json = ?
               WHERE automation_id = ? AND status = 'queued'""",
            (due, _dump({"scheduled_for": due}), job_id),
        )

    # In the conversation --------------------------------------------------

    def jobs_here(self) -> list[JobDefinition]:
        """The definitions that go on in this conversation, the oldest first."""
        with self._read():
            rows = self._conn.execute(
                """SELECT * FROM automations WHERE session_id = ? AND action = 'here' AND status = 'active'
                   ORDER BY created_at""",
                (self.session_id,),
            ).fetchall()
        return [self._job_from_row(row) for row in rows]

    def due_here(self, *, now: float | None = None) -> list[str]:
        """The runs waiting for this conversation. Works without a scheduler host for whatever goes by the clock."""
        now = time.time() if now is None else float(now)
        with self._read():
            due = self._conn.execute(
                """SELECT 1 FROM automations WHERE session_id = ? AND action = 'here' AND status = 'active'
                   AND trigger_type IN ('once', 'interval', 'cron') AND next_run_at <= ? LIMIT 1""",
                (self.session_id, now),
            ).fetchone()
        if due is not None:
            with self._write():
                self._materialize_timed_locked("action = 'here'", now)
        with self._read():
            rows = self._conn.execute(
                """SELECT r.id FROM durable_runs r JOIN automations a ON a.id = r.automation_id
                   WHERE r.session_id = ? AND a.action = 'here' AND r.status = 'queued' AND r.scheduled_for <= ?
                   ORDER BY r.scheduled_for""",
                (self.session_id, now),
            ).fetchall()
        return [str(row["id"]) for row in rows]

    def start_here(self, run_id: str, *, now: float | None = None) -> JobRun | None:
        """None when it was cancelled while it waited for the conversation."""
        with self._write():
            started = self._conn.execute(
                """UPDATE durable_runs SET status = 'running', attempt = attempt + 1, started_at = ?
                   WHERE id = ? AND session_id = ? AND status = 'queued'""",
                (time.time() if now is None else now, run_id, self.session_id),
            ).rowcount
        return self.get_run(run_id) if started else None

    def finish_here(self, run_id: str, *, status: str, result: str = "", error: str = "", now: float | None = None) -> JobRun:
        """Close the run. An interval counts from its end, or a long one would leave the conversation no pause."""
        now = time.time() if now is None else float(now)
        run = self.finish_run(run_id, status=status, result=result, error=error, now=now)
        job = self.get_job(run.job_id)
        if job.trigger.type == "interval" and job.trigger.every_seconds:
            with self._write():
                self._conn.execute(
                    "UPDATE automations SET next_run_at = ? WHERE id = ? AND status = 'active'",
                    (now + job.trigger.every_seconds, job.id),
                )
        return run

    def recover_here(self) -> None:
        """End what a stopped process left running. Only the process that has the conversation open may call this."""
        now = time.time()
        with self._write():
            self._conn.execute(
                """UPDATE durable_runs SET status = 'unknown', ended_at = ?, error = ?
                   WHERE session_id = ? AND status = 'running'
                     AND automation_id IN (SELECT id FROM automations WHERE action = 'here')""",
                (now, "Wright stopped while the conversation worked on this; it was not repeated", self.session_id),
            )

    def end_conversation(self, session_id: str, reason: str) -> int:
        """Cancel what would go on in a conversation that no longer exists. Returns how many there were."""
        with self._read():
            rows = self._conn.execute(
                """SELECT id FROM automations
                   WHERE session_id = ? AND action = 'here' AND status IN ('active', 'paused')""",
                (session_id,),
            ).fetchall()
        for row in rows:
            self.cancel_job(str(row["id"]), reason)
        return len(rows)

    def count_runs(self, job_id: str) -> int:
        with self._read():
            return int(self._conn.execute(
                "SELECT COUNT(*) FROM durable_runs WHERE automation_id = ?", (job_id,),
            ).fetchone()[0])


__all__ = ["_DeliveriesMixin"]
