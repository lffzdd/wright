"""What a person typed: a message for the agent, or with ``!`` in front a command of their own.

Only the places where a person types may use this. A prompt from a script, a
schedule, an editor or a tool goes to ``SessionService.submit`` as it is.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ..application.session_runtime.errors import SessionServiceError
from ..common.errors import coded
from ..domain.model.session.user_command import typed_command


def send_typed(
    service: Any, text: str, command_id: str, images: Sequence[tuple[str, bytes]] = (), **files: list[Any] | None,
) -> dict[str, Any]:
    """Send ``text``. ``files`` are the attachments, documents, references and quotes that go with a message.

    ``images`` are names and contents of further attachments, stored now.
    """
    command = typed_command(text)
    if not command:
        if images:
            stored = [str(service.add_attachment(service.session_id, name, data)["id"]) for name, data in images]
            files["attachment_ids"] = list(dict.fromkeys([*(files.get("attachment_ids") or []), *stored]))
        return service.submit(text, command_id, **files)
    if images or any(files.values()):
        raise coded(
            SessionServiceError("a command after ! takes no files; remove them or send a message"),
            "error.command_takes_no_files",
        )
    return service.run_user_command(command, command_id)
