"""What a person typed: a message for the agent, or with ``!`` in front a command of their own.

Only the places where a person types may use this. A prompt from a script, a
schedule, an editor or a tool goes to ``SessionService.submit`` as it is.
"""

from __future__ import annotations

from typing import Any

from ..application.session_runtime.errors import SessionServiceError
from ..common.errors import coded
from ..domain.model.session.user_command import typed_command


def send_typed(service: Any, text: str, command_id: str, **files: list[Any] | None) -> dict[str, Any]:
    """Send ``text``. ``files`` are the attachments, documents and references that go with a message."""
    command = typed_command(text)
    if not command:
        return service.submit(text, command_id, **files)
    if any(files.values()):
        raise coded(
            SessionServiceError("a command after ! takes no files; remove them or send a message"),
            "error.command_takes_no_files",
        )
    return service.run_user_command(command, command_id)
