"""Read and cooperative-cancel operations for one agent delegation.

The control plane remains the record owner. These methods do not project that
record onto another status machine.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from ...domain.model.agent import (
    TERMINAL_AGENT_TASK_STATUSES,
    AgentControlError,
    AgentTaskRecord,
)
from .identity import (
    ExecutionIdentity,
    ExecutionNotFound,
    ExecutionWaitCancelled,
)


class AgentExecution:
    def __init__(self, control, identity: ExecutionIdentity) -> None:
        self._control = control
        self._identity = identity

    def get(self, agent_task_id: str) -> AgentTaskRecord:
        self._identity.require(agent_task_id, "agent")
        return self._load(agent_task_id)

    def wait(
        self,
        agent_task_id: str,
        *,
        timeout: float,
        cancellation_check: Callable[[], bool] | None = None,
        message_waiting: Callable[[], bool] | None = None,
    ) -> AgentTaskRecord:
        if timeout < 0:
            raise ValueError("timeout must be >= 0")
        self._identity.require(agent_task_id, "agent")
        deadline = time.monotonic() + timeout
        while True:
            record = self._load(agent_task_id)
            if record.status in TERMINAL_AGENT_TASK_STATUSES:
                return record
            if cancellation_check is not None and cancellation_check():
                raise ExecutionWaitCancelled(agent_task_id)
            remaining = deadline - time.monotonic()
            if remaining <= 0 or (message_waiting is not None and message_waiting()):
                return record
            time.sleep(min(0.05, remaining))

    def cancel(self, agent_task_id: str, reason: str) -> tuple[AgentTaskRecord, bool]:
        """Request cooperative cancellation. Return the record and whether it was already terminal."""
        self._identity.require(agent_task_id, "agent")
        current = self._load(agent_task_id)
        already = current.status in TERMINAL_AGENT_TASK_STATUSES
        if not already:
            self._control.request_cancel(agent_task_id, reason[:1_000])
        return self._load(agent_task_id), already

    def tree(self, root_turn_id: str | None) -> list:
        return self._control.tree_summary(root_turn_id)

    def limits(self) -> dict:
        return self._control.config.to_dict()

    def _load(self, agent_task_id: str) -> AgentTaskRecord:
        try:
            return self._control.get(agent_task_id)
        except AgentControlError as exc:
            raise ExecutionNotFound("agent", agent_task_id) from exc


_NOTICE_RESULT = 6_000


def how_to_go_on(record: AgentTaskRecord) -> str:
    """Said with every result: told only in the tool's description, models start another one each time."""
    if record.parent_id is not None or record.status not in TERMINAL_AGENT_TASK_STATUSES:
        return ""
    if record.preset:
        return (
            f"This is {record.agent} for this conversation now, and it keeps what it read and did. Give it all further work "
            f"of its kind, also a new piece: spawn_agent with this agent_task_id. Another {record.agent} only for work at "
            "the same time, or when the user wants a fresh start."
        )
    return (
        "It keeps what it read and did. Give this agent_task_id to spawn_agent for a correction, a closer look or the next "
        "step of this work; a review of it goes to a new one."
    )


def agent_completion_notice(control, agent_task_id: str) -> dict | None:
    """Model event for a finished delegation. Native status is not rewritten."""
    try:
        record = control.get(agent_task_id)
    except AgentControlError:
        return None
    body = {
        "agent_task_id": record.id[:100],
        "object": "agent",
        "status": record.status,
        "root_turn_id": record.root_turn_id[:180],
        "description": record.task[:500],
        **({"answers": record.last_message[:500]} if record.last_message else {}),
        "result": record.result[:_NOTICE_RESULT],
        "output": "",
        "error": record.error[:1_000],
        "returncode": None,
        "cancel_requested": record.cancel_requested,
        "cancel_reason": record.cancel_reason[:500],
        "round": record.rounds,
        "go_on": how_to_go_on(record),
    }
    if record.user_messages:
        body["told_by_user"] = list(record.user_messages)
        body["note"] = "The user told this agent directly what is in told_by_user. Take it into account."
    if record.worktree:
        body["worktree"] = {"path": record.worktree, "changed_files": record.changed_files[:50]}
        body["next"] = "Its changes are only in its own worktree. merge_agent brings them into your directory."
    return {
        "type": "task_notification",
        "follow_up": (
            "This is its whole result." if len(record.result) <= _NOTICE_RESULT
            else "The result is cut here. Read all of it with wait_agent and this agent_task_id."
        ),
        "task": body,
    }


__all__ = ["AgentExecution", "agent_completion_notice", "how_to_go_on"]
