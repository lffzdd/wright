"""What the agent is told when a command or an agent in the background ends."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from ...domain.model.agent import AgentControlError
from ...domain.model.session import BACKGROUND_NOTICE_SOURCE, Session
from ...domain.model.tool_names import SHELL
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
    round_ = _round_of(session, identifier)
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
            # An agent that went on after it had ended ends once more.
            and (data.get("round") or 1) >= round_
        ):
            return True
    return False


def _round_of(session: Session, identifier: str) -> int:
    try:
        return session.control_plane.get(identifier).rounds
    except (AgentControlError, AttributeError):
        return 1


def _background_commands(session: Session) -> dict[str, str]:
    """The commands that the history says went on in the background, by id."""
    found = {}
    for record in list(getattr(session, "tool_executions", {}).values()):
        data = record.result.data if record.result is not None else None
        if record.call.name != SHELL or not isinstance(data, dict) or not data.get("command_id") or data.get("terminal") is True:
            continue
        # One that ended has an id too when its output was too long to show whole.
        if data.get("left_running") or "returncode" not in data:
            found[str(data["command_id"])] = str(record.call.arguments.get("command") or "")
    return found


def _gone_notice(command_id: str, command: str) -> dict[str, Any]:
    """About a command of the process that had this session before."""
    return {
        "type": "task_notification",
        "task": {
            "object": "command", "command_id": command_id, "status": "cancelled", "description": command[:500],
            "note": (
                "This session was opened again since. The command was stopped when Wright closed and no longer runs, "
                "and its later output is lost. Start it again if it is still needed. (Only if this conversation is a "
                "copy of one that is still open may the command run there.)"
            ),
        },
    }


class EndedMeanwhile:
    """For the running turn: what ended in the background and the model does not know yet.

    The events stay in the queue. When their turn comes, the history shows that
    the model was told, so they start no turn of their own.
    """

    def __init__(self, rt: WrightRuntime) -> None:
        self._rt = rt
        self._kept: dict[str, None] = {}
        # Commands end with the process that started them, and nobody was there to say so.
        self._gone = frozenset(_background_commands(rt.session_state))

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
        ended = [notice for identifier in unread if (notice := completion_notice(self._rt, identifier)) is not None]
        return [*self._stopped_with_wright(), *ended]

    def _stopped_with_wright(self) -> list[dict[str, Any]]:
        if not self._gone:
            return []
        session = self._rt.session_state
        return [_gone_notice(identifier, command) for identifier, command in _background_commands(session).items()
                if identifier in self._gone and not end_already_read(session, identifier)]


__all__ = ["EndedMeanwhile", "completion_notice", "end_already_read"]
