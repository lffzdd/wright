"""File-based session repository.

This module locates checkpoint files, reads them, and replaces them atomically.
Encoding, link checks, and interrupted-tool recovery live beside it.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import weakref
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ....common.errors import coded
from ....core.git import branch_at
from ....core.logger import get_logger
from ....domain.gateway.session_repository import ISessionRepository
from ....domain.model.session import INTERACTIVE_SESSION_LABEL, Session
from ....domain.model.session.errors import CheckpointError as _CheckpointError
from ....domain.model.session.side import is_side_session, main_session_id
from ....domain.model.session.trial import is_trial_session
from ....domain.model.session.user_text import request_title
from ...permission_transaction import (
    atomic_write,
    register_checkpoint_root,
    transaction,
)
from .codec import (
    _SESSION_ID_PATTERN,
    CHECKPOINT_VERSION,
    _checkpoint_run_status,
    last_talk,
)
from .codec import (
    _deserialize_session as _decode_session,
)
from .encoder import CONTENT_STARTS, CheckpointEncoder, dump_checkpoint
from .partial_reply import PartialReplyFiles

logger = get_logger(__name__)


def _not_found(session_id: str) -> _CheckpointError:
    return coded(
        _CheckpointError(f"checkpoint not found: {session_id}"),
        "error.session_not_found", session_id=session_id,
    )


def _checkpoint_title(session_info: dict[str, Any]) -> str:
    """Mirror ``Session.display_title`` on raw checkpoint data.

    Their label, else the first request; a closed session must not fall back
    to the placeholder label every interactive session starts with.
    """
    label = str(session_info.get("session_label") or "")
    if label and label != INTERACTIVE_SESSION_LABEL:
        return label
    runs = session_info.get("runs")
    if isinstance(runs, dict):
        goals = [
            str(run.get("goal") or "")
            for run in runs.values()
            if isinstance(run, dict) and run.get("source") == "user_input" and run.get("goal")
        ]
        if goals:
            return request_title(goals[0])
    goal = session_info.get("goal")
    return request_title(str(goal.get("objective") or "")) if isinstance(goal, dict) else label


# Files the session directory also holds that are not checkpoints.
_NON_CHECKPOINT_STEMS = frozenset({"open_requests"})

__all__ = ["FileSessionRepository"]


class FileSessionRepository(ISessionRepository):
    """File-based session repository implementation storing atomic JSON snapshots per session."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory.resolve()
        self._save_lock = threading.RLock()
        self._partial_replies = PartialReplyFiles(self.directory)
        # One encoder per live session object; a reloaded session is a new object.
        self._encoders: dict[int, tuple[weakref.ref[Session], CheckpointEncoder]] = {}
        # What this process wrote last to each file, and when each stored session was last talked in.
        self._written: dict[Path, tuple[_Stamp, bytes]] = {}
        self._talks: dict[Path, tuple[_Stamp, float]] = {}
        register_checkpoint_root(self.directory)
        with transaction():
            pass

    def path_for(self, session_id: str) -> Path:
        if _SESSION_ID_PATTERN.fullmatch(session_id) is None:
            raise coded(
                _CheckpointError("invalid session_id"), "error.session_not_found", session_id=session_id,
            )
        return self.directory / f"{session_id}.json"

    def exists(self, session_id: str) -> bool:
        return _SESSION_ID_PATTERN.fullmatch(session_id) is not None and self.path_for(session_id).is_file()

    def save(self, session: Session) -> Path:
        with transaction(), self._save_lock:
            return self._save_unlocked(session)

    def changed_at(self, session_id: str) -> float | None:
        """When the stored session last changed, or None without one."""
        return self.path_for(session_id).stat().st_mtime if self.exists(session_id) else None

    def save_dated(self, session: Session, changed_at: float) -> None:
        """Store a session whose last change was some time ago, so that it takes its place among the others."""
        session.talked_at = changed_at
        path = self.save(session)
        with transaction(), self._save_lock:
            data = json.loads(path.read_text(encoding="utf-8"))
            data["saved_at"] = datetime.fromtimestamp(changed_at, timezone.utc).isoformat()
            atomic_write(path, dump_checkpoint(data))
        os.utime(path, (changed_at, changed_at))

    def _save_unlocked(self, session: Session) -> Path:
        path = self.path_for(session.session_id)
        if not session.workspace_dir.is_dir():
            raise _CheckpointError(
                f"cannot save an unrecoverable session; workspace_dir does not exist: {session.workspace_dir}"
            )
        data = self._encoder_for(session).encode(session)
        content = hashlib.blake2b(data[data.index(CONTENT_STARTS):]).digest()
        # Opening and closing a session leaves its file as it is.
        before = _stamp(path)
        held = self._holds(path, data, content)
        if not held:
            atomic_write(path, data)
        # Among permission changes the write waits for the rest of them, and may still be undone.
        if (stamp := _stamp(path)) is not None and (held or stamp != before):
            self._written[path] = (stamp, content)
        self._partial_replies.drop_outdated(session)
        return path

    def _holds(self, path: Path, data: bytes, content: bytes) -> bool:
        """Whether the file holds this session already, whatever the time it was saved."""
        stamp = _stamp(path)
        if stamp is None:
            return False
        known = self._written.get(path)
        if known is not None and known[0] == stamp:
            return known[1] == content
        try:
            stored, new = json.loads(path.read_text(encoding="utf-8")), json.loads(data)
        except (OSError, ValueError):
            return False
        return isinstance(stored, dict) and {**stored, "saved_at": ""} == {**new, "saved_at": ""}

    def save_partial_reply(self, session: Session, text: str) -> None:
        self.path_for(session.session_id)  # refuses an id that is not a file name
        with self._save_lock:
            self._partial_replies.write(session, text)

    def _encoder_for(self, session: Session) -> CheckpointEncoder:
        self._encoders = {key: kept for key, kept in self._encoders.items() if kept[0]() is not None}
        kept = self._encoders.get(id(session))
        if kept is None:
            kept = self._encoders[id(session)] = (weakref.ref(session), CheckpointEncoder())
        return kept[1]

    def relabel(self, session_id: str, label: str) -> dict[str, Any]:
        """Write a display name onto a checkpoint without requiring a live workspace."""

        path = self.path_for(session_id)
        with transaction(), self._save_lock:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError as exc:
                raise _not_found(session_id) from exc
            except (OSError, json.JSONDecodeError) as exc:
                raise _CheckpointError(f"cannot read checkpoint: {exc}") from exc
            if data.get("version") != CHECKPOINT_VERSION:
                raise _CheckpointError("Unsupported checkpoint version; only version 8 is accepted")
            session = data.setdefault("session", {})
            if not isinstance(session, dict):
                raise _CheckpointError(f"cannot read checkpoint: {session_id}")
            session["session_label"] = label
            atomic_write(path, dump_checkpoint(data))
        return {"session_id": session_id, "user_goal": label, "active": False}

    def set_archived(self, session_id: str, archived: bool) -> None:
        """Mark a checkpoint archived so lists hide it; saving the session again clears the mark."""

        path = self.path_for(session_id)
        with transaction(), self._save_lock:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError as exc:
                raise _not_found(session_id) from exc
            except (OSError, json.JSONDecodeError) as exc:
                raise _CheckpointError(f"cannot read checkpoint: {exc}") from exc
            if not isinstance(data, dict):
                raise _CheckpointError(f"cannot read checkpoint: {session_id}")
            if archived:
                data["archived_at"] = datetime.now().astimezone().isoformat()
            elif data.pop("archived_at", None) is None:
                return
            atomic_write(path, dump_checkpoint(data))

    def delete(self, session_id: str) -> None:
        """Remove a checkpoint for good."""

        path = self.path_for(session_id)
        with transaction(), self._save_lock:
            # First, so that a kill in between leaves nothing of the text without its session.
            self._partial_replies.delete(session_id)
            try:
                path.unlink()
            except FileNotFoundError as exc:
                raise _not_found(session_id) from exc

    def keep_newest(self, count: int) -> None:
        """Delete all but the ``count`` sessions saved last."""
        with transaction(), self._save_lock:
            paths = sorted(self._checkpoint_paths(), key=lambda path: path.stat().st_mtime_ns, reverse=True)
            for path in paths[count:]:
                path.unlink(missing_ok=True)

    def load(self, session_id: str) -> Session:
        return self.load_with_saved_at(session_id)[0]

    def load_with_saved_at(self, session_id: str) -> tuple[Session, float]:
        """Return one decoded checkpoint and its observation time atomically."""
        with transaction():
            path = self.path_for(session_id)
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError as exc:
                raise _not_found(session_id) from exc
            except (OSError, json.JSONDecodeError) as exc:
                raise _CheckpointError(f"cannot read checkpoint: {exc}") from exc
            partial = self._partial_replies.read(session_id)
        session = _decode_session(data)
        talked_at = session.talked_at
        if partial is not None and partial.continues(session):
            session.record_cut_off_reply(partial.text)
        try:
            saved_at = datetime.fromisoformat(data["saved_at"]).timestamp()
        except (KeyError, TypeError, ValueError) as exc:
            raise _CheckpointError("checkpoint saved_at must be an ISO timestamp") from exc
        # Reading it is not talking in it, also when that adds what a killed process left open.
        session.talked_at = last_talk(data["session"], saved_at) if session.message_records else talked_at
        return session, saved_at

    def _checkpoint_paths(self) -> list[Path]:
        """Checkpoint files only; other bookkeeping shares this directory."""
        if not self.directory.is_dir():
            return []
        return [
            path
            for path in self.directory.glob("*.json")
            if _SESSION_ID_PATTERN.fullmatch(path.stem)
            and path.stem not in _NON_CHECKPOINT_STEMS
            and not is_side_session(path.stem)  # reached through its main session only
            and not is_trial_session(path.stem)  # nobody means to go back to it
        ]

    def trial_session_ids(self) -> list[str]:
        """What is still saved of conversations on the workbench."""
        if not self.directory.is_dir():
            return []
        return [path.stem for path in self.directory.glob("*.json") if is_trial_session(path.stem)]

    def side_session_ids(self, session_id: str) -> list[str]:
        """The saved side conversations of a session, the last used first."""
        if not self.directory.is_dir():
            return []
        paths = [path for path in self.directory.glob("*-side*.json") if main_session_id(path.stem) == session_id]
        return [path.stem for path in self._by_last_talk(paths, len(paths))]

    def list_side_sessions(self, session_id: str) -> list[dict[str, Any]]:
        """Each with its title, empty while nothing was asked in it."""
        listed: list[dict[str, Any]] = []
        for side_id in self.side_session_ids(session_id):
            try:
                data = json.loads(self.path_for(side_id).read_text(encoding="utf-8"))
                title = _checkpoint_title(data["session"])
                listed.append({
                    "session_id": side_id, "talked_at": _iso(self._talked_at(self.path_for(side_id))),
                    "title": "" if title == INTERACTIVE_SESSION_LABEL else title,
                })
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                logger.debug("skip unreadable checkpoint %s", side_id, exc_info=True)
        return listed

    def _by_last_talk(self, paths: list[Path], count: int) -> list[Path]:
        """The ``count`` sessions talked in last, the latest first.

        A file is never older than the last talk in it, so the ones changed long ago need not be read.
        """
        found: list[tuple[float, Path]] = []
        for changed, path in sorted(((_changed_at(path), path) for path in paths), reverse=True):
            if len(found) >= count and found[count - 1][0] >= changed:
                break
            found.append((self._talked_at(path), path))
            found.sort(reverse=True)
        return [path for _, path in found[:count]]

    def _talked_at(self, path: Path) -> float:
        stamp = _stamp(path)
        if stamp is None:
            return 0  # deleted since it was listed
        known = self._talks.get(path)
        if known is not None and known[0] == stamp:
            return known[1]
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            saved_at = datetime.fromisoformat(data["saved_at"]).timestamp()
            talked = last_talk(data["session"], saved_at) or saved_at
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            talked = _changed_at(path)
        self._talks[path] = (stamp, talked)
        return talked

    def latest_session_id(self) -> str | None:
        if not self.directory.is_dir():
            return None
        candidates = self._checkpoint_paths()
        if not candidates:
            return None
        return next((path.stem for path in self._by_last_talk(candidates, 1)), None)

    def load_latest(self) -> Session:
        with transaction():
            session_id = self.latest_session_id()
            if session_id is None:
                raise coded(_CheckpointError("no checkpoint to resume"), "error.no_saved_session")
            return self.load(session_id)

    def list_recent_sessions(self, limit: int = 5) -> list[dict[str, Any]]:
        if not self.directory.is_dir():
            return []
        candidates = self._checkpoint_paths()
        if not candidates:
            return []
        sorted_paths = self._by_last_talk(candidates, limit)

        results: list[dict[str, Any]] = []
        for path in sorted_paths:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                session_info = data.get("session") if isinstance(data, dict) else None
                if not isinstance(session_info, dict):
                    continue  # not a session checkpoint
                saved_at = data.get("saved_at", "")
                saved_time: float | None = None
                if saved_at:
                    try:
                        dt = datetime.fromisoformat(saved_at).astimezone()
                        saved_time = dt.timestamp()
                    except Exception:
                        logger.debug(
                            "checkpoint timestamp parse failed: %s",
                            saved_at,
                            exc_info=True,
                        )
                results.append({
                    "session_id": path.stem,
                    "talked_at": datetime.fromtimestamp(self._talked_at(path)).strftime("%Y-%m-%d %H:%M:%S"),
                    "status": _checkpoint_run_status(session_info),
                    "user_goal": _checkpoint_title(session_info),
                    "environment": session_info.get("environment", "local"),
                    "work": (session_info.get("work") or {}).get("id", ""),
                    "branch_name": session_info.get("branch_name"),
                    "git_branch": _saved_branch(session_info, saved_time),
                    "execution_root": session_info.get("workspace_dir", ""),
                    "archived": bool(data.get("archived_at")),
                    "recoverable": bool(
                        data.get("version") == CHECKPOINT_VERSION
                        and session_info.get("workspace_dir")
                        and Path(session_info["workspace_dir"]).is_dir()
                    ),
                })
            except Exception:
                logger.debug("skip unreadable checkpoint %s", path, exc_info=True)
                continue
        return results


_Stamp = tuple[int, int, int]


def _stamp(path: Path) -> _Stamp | None:
    """Changes with every write of the file."""
    try:
        found = path.stat()
    except OSError:
        return None
    return found.st_mtime_ns, found.st_size, found.st_ino


def _changed_at(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0  # deleted since it was listed


def _iso(moment: float) -> str:
    return datetime.fromtimestamp(moment, timezone.utc).isoformat()


def _saved_branch(session_info: dict[str, Any], saved_time: float | None) -> str | None:
    """The branch a session was saved on. Older checkpoints did not record it,
    so Git's record of branch switches answers for them."""
    if "git_branch" in session_info:
        return session_info["git_branch"]
    root = session_info.get("workspace_dir")
    if session_info.get("branch_name") or not root or saved_time is None:
        return None
    return branch_at(root, saved_time)
