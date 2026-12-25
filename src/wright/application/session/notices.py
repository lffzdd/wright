"""What the agent is told when a command or an agent in the background ends."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from ...domain.model.session import BACKGROUND_NOTICE_SOURCE, Session
from ..execution.agent_operations import agent_completion_notice
from ..session_runtime.wake import WAKE_SOURCE

if TYPE_CHECKING:
    from ..composition.runtime import WrightRuntime

TASK_ENDED = "TASK_DONE"


def completion_notice(rt: WrightRuntime, identifier: str) -> dict[str, Any] | None:
    """Ask the command owner, then the agent control plane. No flattened task."""
    commands = rt.runtime_resources.commands
    if commands is not None:
        notice = commands.notice(identifier)
        if notice is not None:
            return notice
    return agent_completion_notice(rt.session_state.control_plane, identifier)


def end_already_read(session: Session, identifier: str) -> bool:
    """Whether the conversation already told the model that this task ended, in a tool result or a notice.

    Read from the history, not from a flag: a wait that was cancelled, or a
    result that a rewind removed, never reached the model.
    """
    for record in reversed(session.message_records):
        content = record.message.get("content")
        noticed = record.source in {WAKE_SOURCE, BACKGROUND_NOTICE_SOURCE}
        if not (noticed or record.message.get("role") == "tool") or not isinstance(content, str) or identifier not in content:
            continue
        try:
            body = json.loads(content)
            data = body["runtime_event"].get("task") if noticed else body.get("data")
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        if (
            isinstance(data, dict)
            and (noticed or data.get("terminal") is True)
            and identifier in (data.get("command_id"), data.get("agent_task_id"))
        ):
            return True
    return False


class EndedMeanwhile:
    """For the running turn: what ended in the background and the model does not know yet.

    The events stay in the queue. When their turn comes, the history shows that
    the model was told, so they start no turn of their own.
    """

    def __init__(self, rt: WrightRuntime) -> None:
        self._rt = rt
        self._kept: dict[str, None] = {}

    def keep(self, identifier: str) -> None:
        """This end starts no turn. The next one, whatever starts it, tells the model."""
        self._kept[identifier] = None

    def __call__(self) -> list[dict[str, Any]]:
        events = self._rt.event_queue
        with events.mutex:
            queued = [str(payload) for kind, payload in events.queue if kind == TASK_ENDED]
        # What was told stays kept: a rewind can take the message with it away again.
        unread = [identifier for identifier in dict.fromkeys([*self._kept, *queued])
                  if not end_already_read(self._rt.session_state, identifier)]
        return [notice for identifier in unread if (notice := completion_notice(self._rt, identifier)) is not None]


__all__ = ["EndedMeanwhile", "completion_notice", "end_already_read"]
