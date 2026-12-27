"""Run the command behind ``!command`` on the session's worker, between turns.

The person typed it, so it runs in their own shell with their own account: no
approval, no sandbox. Nothing the model writes can reach this path. No model
request follows; the agent reads the output with the next message.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ...core.logger import get_logger
from ...domain.model.session.user_command import (
    USER_COMMAND_SOURCE,
    UserCommand,
    new_user_command_id,
)

if TYPE_CHECKING:
    from ..composition.runtime import WrightRuntime

logger = get_logger(__name__)

# The command ends when it ends or when the person stops it.
_NO_TIMEOUT = 10 * 365 * 24 * 3600
# Live output beyond this is not sent to the windows; the result still has the beginning and the end.
_LIVE_CHARS = 200_000


class _OwnShell:
    """What ``CommandExecution`` needs of an execution, without a grant: the person needs none."""

    grant = None

    def __init__(self, backend: Any, session: Any) -> None:
        self._backend = backend
        self._session = session
        # In a worktree, where the files that Git does not track are. Cursor gives its commands the first name.
        main = str(session.project_root) if session.environment == "worktree" else ""
        self._environment = {"ROOT_WORKTREE_PATH": main, "WRIGHT_PROJECT_ROOT": main} if main else {}

    def cwd(self):
        return self._backend.resolve_path(str(self._session.get_cwd()))

    def display_path(self, path) -> str:
        return self._backend.display_path(path)

    def start_shell(self, command: str, **_options):
        return self._backend.start_own_shell(command, cwd=self.cwd(), environment=self._environment)


class _Live:
    """Passes output on as it arrives and keeps the end of it for a command that is stopped."""

    def __init__(self, publish) -> None:
        self._publish = publish
        self._sent = 0
        self.tail = ""

    def __call__(self, piece: str) -> None:
        self.tail = (self.tail + piece)[-8_000:]
        if self._sent < _LIVE_CHARS:
            self._sent += len(piece)
            self._publish(piece)


def run_user_command(rt: WrightRuntime, command: str, command_id: str) -> None:
    session = rt.session_state
    identity = new_user_command_id()
    rt.publisher.publish("user_command.started", {"id": identity, "command": command, "command_id": command_id})
    live = _Live(lambda piece: rt.publisher.publish("user_command.output", {"id": identity, "piece": piece}))
    started = time.monotonic()
    try:
        outcome = rt.runtime_resources.commands.execute(
            execution=_OwnShell(rt.agent.executor.backend, session),
            command=command,
            timeout=_NO_TIMEOUT,
            run_in_background=False,
            allow_background=False,
            keep_leftovers=True,
            emit_output=live,
            is_cancelled=rt.cancellation_event.is_set,
            root_turn_id="",
            run_id="",
            access_scope=rt.agent.executor.permissions.snapshot(session).scope,
            set_cwd=lambda path: session.set_cwd(Path(path.value)),
        )
        data = outcome.data or {}
        if outcome.cancelled:
            status, output = "stopped", live.tail
        else:
            status = "completed" if outcome.ok else "failed"
            output = str(data.get("output") or "") if "returncode" in data else outcome.error
    except Exception as exc:
        logger.warning("could not run the user's command", exc_info=True)
        data, status, output = {}, "failed", f"{type(exc).__name__}: {exc}"
    code = data.get("returncode")
    notes = [str(data["message"])] if data.get("message") else []
    if data.get("truncated") and data.get("command_id"):  # nothing of a stopped command is kept
        notes.append(f"Part of the output is left out. shell_output with command_id {data['command_id']} has all of it.")
    result = UserCommand(
        id=identity, command=command, status=status, output=output.rstrip("\n"),
        exit_code=code if isinstance(code, int) else None,
        duration_ms=int((time.monotonic() - started) * 1000), note="\n".join(notes),
    )
    session.append_message({"role": "user", "content": result.message()}, source=USER_COMMAND_SOURCE)
    checkpoint = getattr(rt.agent, "checkpoint", None)
    if callable(checkpoint):
        checkpoint()
    rt.publisher.publish("user_command.finished", result.item())
