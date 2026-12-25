"""The reply that was still arriving, kept beside the checkpoint.

``<session>.reply`` holds the visible text of one unfinished step, replaced
about once a second while it streams. It counts only while the checkpoint has
the same Run open at the same step; the save that stores the step also removes
the file. An unreadable file costs that text and nothing else.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from ....core.logger import get_logger
from ....domain.model.session import Session
from ....domain.model.session.run import TERMINAL_RUN_STATUSES

logger = get_logger(__name__)

_VERSION = 1


@dataclass(frozen=True)
class PartialReply:
    run_id: str
    step: int  # steps finished before this reply
    text: str

    def continues(self, session: Session) -> bool:
        run = session.active_run()
        return (
            run is not None and run.run_id == self.run_id and run.status not in TERMINAL_RUN_STATUSES
            and session.step_count == self.step
        )


class PartialReplyFiles:
    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def _path(self, session_id: str) -> Path:
        return self._directory / f"{session_id}.reply"

    def _temporary(self, session_id: str) -> Path:
        # One name: a session has one owner, and a kill must not leave a new file each time.
        return self._directory / f".{session_id}.reply.tmp"

    def write(self, session: Session, text: str) -> None:
        run = session.active_run()
        if run is None:
            return
        content = json.dumps(
            {"version": _VERSION, "run_id": run.run_id, "step": session.step_count, "text": text}, ensure_ascii=False,
        ).encode("utf-8", "replace")
        temporary = self._temporary(session.session_id)
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, self._path(session.session_id))

    def read(self, session_id: str) -> PartialReply | None:
        try:
            data = json.loads(self._path(session_id).read_bytes())
            if data["version"] != _VERSION:
                return None
            run_id, step, text = data["run_id"], data["step"], data["text"]
            if not (isinstance(run_id, str) and type(step) is int and isinstance(text, str)):
                raise TypeError("wrong field type")
            return PartialReply(run_id, step, text)
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.warning("ignored the unfinished reply of session %s: %s", session_id, type(exc).__name__)
            return None

    def drop_outdated(self, session: Session) -> None:
        """Remove what the checkpoint just written has overtaken. Never fails that save."""
        if not self._path(session.session_id).exists():
            return
        kept = self.read(session.session_id)
        if kept is not None and kept.continues(session):
            return  # saved in the middle of the reply, for example a permission answer
        try:
            self.delete(session.session_id)
        except OSError as exc:  # Windows: another process reads it. It no longer counts either way.
            logger.debug("could not remove an outdated reply: %s", exc)

    def delete(self, session_id: str) -> None:
        self._path(session_id).unlink(missing_ok=True)
        self._temporary(session_id).unlink(missing_ok=True)
