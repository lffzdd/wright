"""Session-owned file snapshots, review patches and conservative undo.

Git determines the working-tree view. This journal records a different thing:
bytes before and after this session wrote a file. Git cleanliness never means
that a journal-known file is absent.

A subagent writes to the journal of the session that started it, under the call
that started it: its edits are part of what that call did, so they are reviewed,
undone and taken back with it.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import stat
import subprocess
import tempfile
import threading
from collections.abc import Container, Mapping
from itertools import pairwise
from pathlib import Path, PurePosixPath
from typing import Any

from ...core.file_lock import FileLock
from ...core.git import git_command
from ...core.paths import session_dir
from ...domain.model.session.side import main_session_id
from ...domain.model.workspace.review import ChangeHead, disposition, preflight
from . import known_files
from .change_lock import workspace_change_lock
from .opened_diffs import OpenedDiffs

MAX_BLOB_BYTES = 1_000_000
MAX_PATCH_BYTES = 1024 * 1024
_LOCKS_GUARD = threading.Lock()
_LOCKS: dict[str, _JournalLock] = {}
_LINE_COUNTS: dict[tuple[Any, ...], dict[str, Any]] = {}
_LINE_COUNTS_KEPT = 5000


class ChangeJournalError(ValueError):
    pass


_UNCERTAIN = "It changed while a background command ran, so the edit may be yours; undo would lose it."


class _JournalLock:
    """Reentrant within a thread, exclusive across instances and processes."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.thread_lock = threading.RLock()
        self.local = threading.local()

    def __enter__(self):
        self.thread_lock.acquire()
        depth = getattr(self.local, "depth", 0)
        try:
            if depth == 0:
                self.directory.mkdir(parents=True, exist_ok=True)
                self.local.file_lock = FileLock(self.directory / "journal.lock")
                self.local.file_lock.acquire()
            self.local.depth = depth + 1
            return self
        except BaseException:
            self.thread_lock.release()
            raise

    def __exit__(self, exc_type, exc, tb):
        self.local.depth -= 1
        try:
            if self.local.depth == 0:
                self.local.file_lock.release()
        finally:
            self.thread_lock.release()


def _journal_lock(directory: Path) -> _JournalLock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(str(directory), _JournalLock(directory))


class _Capture(dict[str, dict[str, Any]]):
    """The files as they were, and how many calls each had recorded by then."""

    recorded: dict[str, int]


# Written by package managers and interpreters. Files in them are nobody's work,
# also where no .gitignore says so yet; ones that Git tracks still count.
_INSTALLED_FOLDERS = frozenset({"node_modules", "__pycache__", ".venv"})


# A file that marks its folder as a virtual environment, or as output that can be
# made again: Cargo's target and the caches of many tools carry the second one.
_FOLDER_MARKS = ("pyvenv.cfg", "CACHEDIR.TAG")


def _without_marked_folders(paths: set[str]) -> set[str]:
    marked = tuple(path[:-len(mark)] for path in paths for mark in _FOLDER_MARKS if path.endswith(f"/{mark}"))
    return {path for path in paths if not path.startswith(marked)} if marked else paths


class SessionChangeJournal:
    def __init__(self, session: Any) -> None:
        project = Path(getattr(session, "project_root", None) or session.workspace_dir)
        self.project_root = project.expanduser().resolve()
        self.execution_root = Path(session.workspace_dir).expanduser().resolve()
        owner = getattr(session, "changes_owner", None)
        own = str(session.session_id)
        # What a side conversation changes is reviewed with the changes of its main session.
        self.session_id = str(owner[0]) if owner else main_session_id(own) or own
        self._owner_call = str(owner[1]) if owner else ""
        if not self.session_id or self.session_id in {".", ".."} or Path(self.session_id).name != self.session_id or "\\" in self.session_id:
            raise ChangeJournalError("invalid session id")
        self.directory = session_dir(self.project_root) / "changes" / self.session_id
        self._lock = _journal_lock(self.directory)
        self._held: dict[str, dict[str, Any]] = {}

    def note_text(self, absolute: Path, *, before: str | None, after: str,
                  existed: bool, call_id: str, tool_name: str) -> None:
        relative = self._relative(absolute)
        if relative is None:
            return
        info = self._read_path(relative)
        actual = info.get("bytes")
        # File tools decode before text. Match the output encoding rather than
        # inventing UTF-8 bytes for a UTF-16/BOM file.
        encoding = "utf-8"
        if isinstance(actual, bytes):
            if actual.startswith((b"\xff\xfe", b"\xfe\xff")):
                encoding = "utf-16-le" if actual.startswith(b"\xff\xfe") else "utf-16-be"
                before_bytes = None if before is None else actual[:2] + before.encode(encoding)
            else:
                encoding = "utf-8-sig" if actual.startswith(b"\xef\xbb\xbf") else "utf-8"
                before_bytes = None if before is None else before.encode(encoding)
        else:
            before_bytes = None if before is None else before.encode(encoding)
        self._record_task(
            relative, kind="modify" if existed else "add", before=before_bytes,
            after=actual if isinstance(actual, bytes) else after.encode(encoding),
            call_id=call_id, tool_name=tool_name,
            before_info={"exists": existed, "mode": info.get("mode"),
                         "sha256": _sha(before_bytes), "bytes": before_bytes},
            after_info=info,
        )

    def note_bytes(self, absolute: Path, *, before: bytes | None, call_id: str, tool_name: str) -> None:
        """A tool wrote a file that is not text. ``before`` is None for a new one."""
        relative = self._relative(absolute)
        if relative is None:
            return
        info = self._read_path(relative)
        self._record_task(
            relative, kind="add" if before is None else "modify", before=before, after=info.get("bytes"),
            call_id=call_id, tool_name=tool_name,
            before_info={"exists": before is not None, "mode": info.get("mode"), "sha256": _sha(before), "bytes": before},
            after_info=info,
        )

    def capture(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            self.ensure_baseline()
            captured = _Capture(self._snapshot())
            captured.recorded = self.recorded_calls()
            return captured

    def recorded_calls(self) -> dict[str, int]:
        """How many calls changed each file so far."""
        return {path: len(head.get("calls") or []) for path, head in (self._load().get("heads") or {}).items()}

    def commit_capture(self, before: dict[str, dict[str, Any]], *, call_id: str,
                       tool_name: str, uncertain: bool = False) -> list[str]:
        """Record what changed since ``before``; ``uncertain`` when the person may have made some of it.

        Returns the files that are new.
        """
        with self._lock:
            return self._apply_delta(before, self._snapshot(before), call_id=call_id, tool_name=tool_name, uncertain=uncertain)

    def hold(self, command_id: str, before: dict[str, dict[str, Any]], *, call_id: str) -> None:
        """A command goes on in the background: record its changes so far, and watch for more."""
        with self._lock:
            # One look at the files for both: the command writes on, and nothing may fall between two.
            now = self.capture()
            self._apply_delta(before, now, call_id=call_id, tool_name="shell")
            now.recorded = self.recorded_calls()
            self._held[command_id] = {"before": now, "call_id": call_id}

    def finish_held(self, command_id: str) -> None:
        with self._lock:
            held = self._held.pop(command_id, None)
        if held is not None:
            # A server can run for hours while the person edits the same files.
            # Contents do not tell whose change it was, so none of it is undone.
            self.commit_capture(held["before"], call_id=held["call_id"], tool_name="shell", uncertain=True)

    def ensure_baseline(self) -> None:
        with self._lock:
            state = self._load()
            if state.get("baseline_ready"):
                return
            state["baseline"] = {path: item["sha256"] for path, item in self._snapshot().items()}
            state["preexisting_paths"] = [path for _, path in _status_paths(self.execution_root)]
            state["baseline_ready"] = True
            state["version"] = 2
            self._save(state)

    def projection(self, patches: bool = False) -> dict[str, Any]:
        """Every file this session changed. ``patches`` adds the diff to each that is not too long to show at once."""
        with self._lock:
            self.ensure_baseline()
            state = self._load()
            heads = state.get("heads") or {}
            baseline = state.get("baseline") or {}
            preexisting = state.get("preexisting_paths", list(baseline) if state.get("version", 1) < 2 else [])
            # Review needs actual current bytes for owned/diagnostic paths,
            # not a repeated full-repository capture on every UI refresh.
            current = {path: self._read_path(path) for path in set(heads) | set(preexisting)}
            git_head = self._git_head()
            changes: list[dict[str, Any]] = []
            diffs: dict[str, str] = {}
            for path, raw in sorted(heads.items()):
                if _back_as_it_was(raw):
                    continue
                info = current.get(path) or self._read_path(path)
                head = _head_from_dict(path, raw)
                live = disposition(head, current_sha256=info.get("sha256"), exists=bool(info.get("exists")))
                if raw.get("ownership_conflict") or (raw.get("after_mode") is not None and info.get("mode") != raw["after_mode"]):
                    live = "conflict"
                details = self._patch_details(path, raw)
                diffs[path] = details["patch"]
                committed = self._committed(path, raw, info, git_head)
                contains_committed = bool(raw.get("contains_committed_edits") or self._crosses_commit(path, raw, git_head))
                unknown_commit_base = "commit_base" not in raw and "recorded_head" not in raw
                reason = ""
                if info.get("unsupported"):
                    reason = str(info["unsupported"])
                elif live == "conflict":
                    reason = "The file was changed outside this task; undo would overwrite later edits."
                elif live == "unsafe" or details.get("unavailable"):
                    reason = str(details.get("reason") or "Stored bytes are unavailable for safe undo.")
                elif raw.get("uncertain"):
                    reason = _UNCERTAIN
                elif committed:
                    reason = "This task edit is already committed; inspect it as history."
                elif contains_committed:
                    reason = "This task spans a commit; its original undo snapshot is historical."
                elif unknown_commit_base:
                    reason = "This older task has no recorded Git baseline; its historical undo cannot be verified."
                changes.append({
                    **raw, "path": path, "state": live,
                    "current_sha256": info.get("sha256"),
                    "additions": details["additions"], "deletions": details["deletions"],
                    "binary": details["binary"], "truncated": details["truncated"],
                    "committed": committed, "history": committed or contains_committed or unknown_commit_base,
                    "can_revert": live in {"task", "accepted"} and not reason,
                    "reason": reason,
                })
            _annotate_renames(changes)
            if patches:
                _bring_diffs(changes, diffs)
            # Keep diagnostics for older journals without counting untouched
            # preexisting/external files as session-owned changes.
            unowned = []
            for path in sorted(set(preexisting) - set(heads)):
                info = current.get(path) or self._read_path(path)
                expected = baseline.get(path)
                if expected is None and info.get("sha256") is None:
                    continue
                unowned.append({"path": path, "state": "preexisting" if expected == info.get("sha256") else "external",
                                "origin": "preexisting", "reversible": False, "can_revert": False})
            return {
                "scope": "session", "session_id": self.session_id,
                "execution_root": str(self.execution_root), "changes": changes,
                "unowned_changes": unowned, "revision": self._revision(state, current),
                "semantics": {"accept": "mark a task edit as reviewed; the bytes are already on disk",
                              "revert": "restore bytes from before this task first changed the file"},
            }

    def changes_by(self, call_ids: Container[str], *, since: Mapping[str, int] | None = None) -> list[dict[str, Any]]:
        """What only these calls did to each file, whatever the session did before or after them.

        ``since`` is an earlier ``recorded_calls``. It leaves out older calls of the
        same id: some providers number calls per reply.
        """
        with self._lock:
            return self._changes_of(self._load()["heads"], call_ids, since or {})

    def turn_changes(self, call_ids: Container[str]) -> list[dict[str, Any]]:
        """``changes_by`` for reading: short diffs come along, ``turn_patch`` has the others."""
        with self._lock:
            changes = self._changes_of(self._load()["heads"], call_ids, {})
            _bring_diffs(changes, {row["path"]: self._patch_details(row["path"], row)["patch"] for row in changes})
        # Undo works on the whole session: later turns may build on what this one did.
        kept = ("path", "kind", "origin", "additions", "deletions", "binary", "truncated",
                "display_kind", "rename_with", "patch")
        return [{key: row[key] for key in kept if key in row} for row in changes]

    def before(self, call_ids: Container[str]) -> dict[str, bytes | None]:
        """The files these calls changed, as they were before; None for one that was not there."""
        with self._lock:
            return {
                name: self._blob(row["before_sha256"]) if exists else None
                for row in self._changes_of(self._load()["heads"], call_ids, {})
                for name, exists in ((row["path"], row["before_exists"]),)
            }

    def turn_patch(self, path: str, call_ids: Container[str]) -> dict[str, Any]:
        _relative_parts(path)
        with self._lock:
            row = next((row for row in self._changes_of(self._load()["heads"], call_ids, {}) if row["path"] == path), None)
            if row is None:
                raise ChangeJournalError("path is not a recorded change of this turn")
            if row.get("old_path"):
                patch = f"diff --git a/{row['old_path']} b/{path}\nsimilarity index 100%\nrename from {row['old_path']}\nrename to {path}\n"
                return {"path": path, "binary": False, "truncated": False, "patch": patch}
            return {"path": path, **self._patch_details(path, row)}

    def changes_by_group(self, groups: Mapping[str, Container[str]]) -> dict[str, list[dict[str, Any]]]:
        """``changes_by`` for several groups of calls, reading the journal once. A group it knows nothing of is left out."""
        with self._lock:
            heads = self._load()["heads"]
            recorded = {call.get("call_id") for raw in heads.values() for call in raw.get("calls") or []}
            return {
                name: self._changes_of(heads, call_ids, {}) for name, call_ids in groups.items()
                if any(call_id in call_ids for call_id in recorded)
            }

    def _changes_of(
        self, heads: Mapping[str, Any], call_ids: Container[str], since: Mapping[str, int],
    ) -> list[dict[str, Any]]:
        changes: list[dict[str, Any]] = []
        for path, raw in sorted(heads.items()):
            calls = [
                call for call in (raw.get("calls") or [])[since.get(path, 0):]
                if call.get("call_id") in call_ids and "before_exists" in call
            ]
            if not calls or _call_token(calls[0], "before") == _call_token(calls[-1], "after"):
                continue
            first, last = calls[0], calls[-1]
            row = {
                **raw, "path": path, "calls": calls,
                "kind": "add" if not first["before_exists"] else "delete" if not last["after_exists"] else "modify",
                **{f"before_{key}": first.get(f"before_{key}") for key in ("sha256", "mode", "exists")},
                **{f"after_{key}": last.get(f"after_{key}") for key in ("sha256", "mode", "exists")},
            }
            changes.append({**row, **self._line_counts(path, row)})
        _annotate_renames(changes)
        return changes

    def _line_counts(self, path: str, row: dict[str, Any]) -> dict[str, Any]:
        """Lines added and removed. Kept, because a page asks again for every turn and stored bytes never change."""
        key = (str(self.directory), row.get("before_sha256"), row.get("after_sha256"),
               bool(row.get("binary")), bool(row.get("truncated")))
        counts = _LINE_COUNTS.get(key)
        if counts is None:
            details = self._patch_details(path, row)
            counts = {name: details[name] for name in ("additions", "deletions", "binary")}
            if len(_LINE_COUNTS) >= _LINE_COUNTS_KEPT:
                _LINE_COUNTS.clear()
            _LINE_COUNTS[key] = counts
        return counts

    def patch(self, path: str) -> dict[str, Any]:
        # The diff reads immutable journal blobs, so a later symlink or missing
        # worktree must disable undo without hiding the historical task patch.
        _relative_parts(path)
        with self._lock:
            view = self.projection()
            item = next((row for row in view["changes"] if row["path"] == path), None)
            if item is None:
                raise ChangeJournalError("path is not a recorded task change")
            if item.get("display_kind") == "rename":
                source = item["path"] if item["kind"] == "delete" else item["rename_with"]
                destination = item["rename_with"] if item["kind"] == "delete" else item["path"]
                heads = self._load()["heads"]
                old_mode, new_mode = heads[source].get("before_mode"), heads[destination].get("after_mode")
                modes = f"old mode {stat.S_IFREG | old_mode:06o}\nnew mode {stat.S_IFREG | new_mode:06o}\n" if old_mode is not None and new_mode is not None and old_mode != new_mode else ""
                return {**item, "scope": "session", "revision": view["revision"],
                        "old_path": source, "new_path": destination,
                        "patch": f"diff --git a/{source} b/{destination}\n" + modes + f"similarity index 100%\nrename from {source}\nrename to {destination}\n"}
            return {**item, **self._patch_details(path, self._load()["heads"][path]),
                    "scope": "session", "revision": view["revision"]}

    def accept(self, paths: list[str], *, confirm: bool, expected_revision: str | None = None) -> dict[str, Any]:
        return self._batch("accept", paths, confirm=confirm, expected_revision=expected_revision)

    def revert(self, paths: list[str], *, confirm: bool, expected_revision: str | None = None) -> dict[str, Any]:
        return self._batch("revert", paths, confirm=confirm, expected_revision=expected_revision)

    def _batch(self, action: str, paths: list[str], *, confirm: bool,
               expected_revision: str | None = None) -> dict[str, Any]:
        if not confirm:
            raise ChangeJournalError("confirmation is required")
        if not paths:
            raise ChangeJournalError("at least one path is required")
        unique = list(dict.fromkeys(paths))
        with workspace_change_lock(self.execution_root), self._lock:
            for path in unique:
                self._target(path)
            view = self.projection()
            if expected_revision is not None and expected_revision != view["revision"]:
                raise ChangeJournalError("changes are stale; refresh before undoing this task")
            rows = {item["path"]: item for item in view["changes"]}
            checked = preflight(action, [(path, rows.get(path, {}).get("state", "external")) for path in unique])
            for item in checked:
                row = rows.get(item["path"], {})
                if action == "revert" and not row.get("can_revert", False):
                    item.update(result="blocked", reason=row.get("reason", "This path is not owned by the task."))
                if row.get("rename_with") and row["rename_with"] not in unique:
                    item.update(result="blocked", reason="Undo both paths of a rename together.")
            if any(item["result"] == "blocked" for item in checked):
                return {"ok": False, "applied": False, "action": action, "results": checked}
            state = self._load()
            backups = {path: self._read_path(path) for path in unique}
            if self._revision(state, backups) != view["revision"]:
                raise ChangeJournalError("files changed during undo preflight; refresh and retry")
            # Validate every blob and target before the first write.
            undo_tokens: dict[str, tuple[Any, ...]] = {}
            if action == "revert":
                for path in unique:
                    head = state["heads"][path]
                    self._blob(head.get("before_sha256"))
                    self._blob(head.get("after_sha256"))
                    before_sha = head.get("before_sha256")
                    undo_tokens[path] = (
                        before_sha is not None,
                        before_sha,
                        (head.get("before_mode") if head.get("before_mode") is not None else backups[path].get("mode", 0o644)) if before_sha is not None else None,
                        None,
                    )
            attempted: list[str] = []
            try:
                for path in unique:
                    if action == "accept":
                        attempted.append(path)
                        self._mark_accepted(path)
                    else:
                        # Check once more at the write boundary for external
                        # editors that do not participate in Wright leases.
                        now = self._read_path(path)
                        if _file_token(now) != _file_token(backups[path]):
                            raise ChangeJournalError("file changed during undo; refresh and retry")
                        attempted.append(path)
                        self._restore_before(path)
                        if _file_token(self._read_path(path)) != undo_tokens[path]:
                            raise ChangeJournalError("file changed while undoing this task; refresh and retry")
                state = self._load()
                if action == "revert":
                    for path in unique:
                        if _file_token(self._read_path(path)) != undo_tokens[path]:
                            raise ChangeJournalError("file changed before undo finished; later edits were preserved")
                    for path in unique:
                        state.get("heads", {}).pop(path, None)
                    self._save(state)
            except Exception as exc:
                rollback_errors: list[str] = []
                rollback_results: dict[str, str] = {}
                if action == "revert":
                    rollback_results, rollback_errors = self._roll_back(attempted, backups, undo_tokens)
                return {"ok": False, "applied": False, "action": action,
                        "error": str(exc), "rollback_errors": rollback_errors,
                        "results": [{**item, "result": rollback_results.get(item["path"], "not_applied")} for item in checked]}
            return {"ok": True, "applied": True, "action": action,
                    "results": [{**item, "result": "applied"} for item in checked]}

    def _roll_back(self, attempted: list[str], backups: dict[str, dict[str, Any]],
                   written: dict[str, tuple[Any, ...]]) -> tuple[dict[str, str], list[str]]:
        """Put back what a failed batch wrote, except where someone wrote after it."""
        results: dict[str, str] = {}
        errors: list[str] = []
        for path in reversed(attempted):
            try:
                info = backups[path]
                now = _file_token(self._read_path(path))
                if now == _file_token(info):
                    results[path] = "not_applied"
                    continue
                if now != written[path]:
                    results[path] = "rollback_conflict"
                    errors.append(f"{path}: changed outside this undo; its latest contents were preserved")
                    continue
                self._write_bytes(self._target(path), info.get("bytes"), info.get("mode"), expected=written[path])
                results[path] = "rolled_back"
            except Exception as rollback:
                results[path] = "rollback_failed"
                errors.append(f"{path}: {rollback}")
        return results, errors

    def rewind_plan(self, dropped: set[str], kept: set[str]) -> dict[str, Any]:
        """What restoring files to before the ``dropped`` calls would do; changes nothing.

        ``kept`` holds the calls that stay in the conversation. ``action`` is
        ``restore``, ``delete``, ``unchanged`` or ``blocked`` with a reason.
        ``shell_calls`` are the commands a file changed under: the person may
        have saved it meanwhile, which its contents do not tell.
        """
        with self._lock:
            files = [
                self._rewind_row(path, raw, dropped, kept)
                for path, raw in sorted((self._load().get("heads") or {}).items())
                if any(call.get("call_id") in dropped for call in raw.get("calls") or [])
            ]
            _block_half_renames(files)
            token = json.dumps([[row["path"], row["action"], row["from"], row["to"]] for row in files], sort_keys=True)
            return {
                "files": [{key: row[key] for key in ("path", "action", "reason", "shell_calls")} for row in files],
                "revision": hashlib.sha256(token.encode()).hexdigest(),
                "rows": files,
            }

    def _rewind_row(self, path: str, raw: dict[str, Any], dropped: set[str], kept: set[str]) -> dict[str, Any]:
        calls = raw["calls"]
        first = next(index for index, call in enumerate(calls) if call.get("call_id") in dropped)
        tail = calls[first:]
        current = self._read_path(path)
        now = _file_token(current)
        row = {"path": path, "first": first, "tail": tail, "action": "blocked", "reason": "", "from": now, "to": None,
               "shell_calls": [str(call["call_id"]) for call in tail if call.get("tool_name") == "shell"]}
        # Some providers number calls per reply, so one id can name two calls.
        if any(call.get("call_id") not in dropped or call.get("call_id") in kept for call in tail):
            row["reason"] = "A part of the conversation that stays may have changed it too."
            return row
        if any("before_exists" not in call for call in tail):
            row["reason"] = "Recorded by an older version of Wright, without the contents before this turn."
            return row
        row["to"] = target = _call_token(tail[0], "before")
        if now == target:
            row["action"] = "unchanged"
            return row
        if any(call.get("uncertain") for call in tail):
            row["reason"] = _UNCERTAIN
            return row
        steps_join = all(_call_token(a, "after") == _call_token(b, "before") for a, b in pairwise(tail))
        if current.get("unsupported"):
            row["reason"] = str(current["unsupported"])
        elif now != _call_token(tail[-1], "after") or not steps_join:
            row["reason"] = "Changed outside this conversation as well; restoring would lose those edits."
        elif self._crosses_commit(path, {"commit_base": tail[0].get("head")}, self._git_head()):
            row["reason"] = "Already committed."
        elif current.get("binary") or current.get("truncated"):
            row["reason"] = "Binary or large files are not kept for undo."
        else:
            try:
                if target[0] and target[1] is None:
                    raise ChangeJournalError("the earlier contents could not be read")
                self._blob(target[1])
                row["action"] = "restore" if target[0] else "delete"
            except ChangeJournalError:
                row["reason"] = "Its earlier contents were not kept."
        return row

    def rewind(self, dropped: set[str], kept: set[str], *, expected_revision: str) -> list[str]:
        """Restore every file the plan can restore, or none; return their paths."""
        with workspace_change_lock(self.execution_root), self._lock:
            plan = self.rewind_plan(dropped, kept)
            if plan["revision"] != expected_revision:
                raise ChangeJournalError("files changed since the list was shown; check it again")
            state = self._load()
            rows = [row for row in plan["rows"] if row["action"] in {"restore", "delete"}]
            backups = {row["path"]: self._read_path(row["path"]) for row in rows}
            written = {row["path"]: row["to"] for row in rows}
            attempted: list[str] = []
            try:
                for row in rows:
                    path, target = row["path"], row["to"]
                    attempted.append(path)
                    self._write_bytes(self._target(path), self._blob(target[1]), target[2], expected=row["from"])
                    if _file_token(self._read_path(path)) != target:
                        raise ChangeJournalError(f"{path} changed while it was restored")
                for row in plan["rows"]:
                    if row["action"] != "blocked":
                        self._forget_calls(state, row)
                self._save(state)
            except Exception as exc:
                _, errors = self._roll_back(attempted, backups, written)
                raise ChangeJournalError("; ".join([f"files were not restored: {exc}", *errors])) from exc
            return [row["path"] for row in rows]

    def _forget_calls(self, state: dict[str, Any], row: dict[str, Any]) -> None:
        """Leave the head as it was before the calls that ``row`` took back."""
        path, before = row["path"], row["tail"][0]
        head = state["heads"][path]
        calls = head["calls"][:row["first"]]
        if not calls:
            del state["heads"][path]
            return
        last = calls[-1]
        # An outside edit between the two is on disk again, and stays a conflict.
        same = last.get("after_sha256") == before["before_sha256"]
        exists = before["before_exists"] if same else last.get("after_exists", last.get("after_sha256") is not None)
        head.update(
            calls=calls, after_sha256=last.get("after_sha256"), after_exists=exists,
            after_mode=before["before_mode"] if same else last.get("after_mode"),
            kind="add" if not head.get("before_exists") else "modify" if exists else "delete",
            recorded_head=last.get("head", head.get("recorded_head")),
            uncertain=any(call.get("uncertain") for call in calls),
        )
        if all("before_exists" in call for call in calls):
            head["ownership_conflict"] = any(
                a["after_sha256"] != b["before_sha256"] for a, b in pairwise(calls)
            )

    def _mark_accepted(self, path: str) -> None:
        state = self._load()
        state["heads"][path]["review"] = "accepted"
        self._save(state)

    def _restore_before(self, path: str) -> None:
        head = self._load()["heads"][path]
        current = self._read_path(path)
        if (current.get("unsupported")
                or current.get("sha256") != head.get("after_sha256")
                or bool(current.get("exists")) != head.get("after_exists", head.get("after_sha256") is not None)
                or (head.get("after_mode") is not None and current.get("mode") != head["after_mode"])):
            raise ChangeJournalError("file changed before undo could write it; later edits were preserved")
        self._write_bytes(self._target(path), self._blob(head.get("before_sha256")), head.get("before_mode"), expected=_file_token(current))

    def _write_bytes(self, target: Path, data: bytes | None, mode: int | None,
                     *, expected: tuple[Any, ...] | None = None) -> None:
        relative = target.relative_to(self.execution_root).as_posix()
        self._target(relative)
        if data is None:
            if expected is not None and _file_token(self._read_path(relative)) != expected:
                raise ChangeJournalError("file changed before undo could write it; later edits were preserved")
            if target.exists():
                if not target.is_file():
                    raise ChangeJournalError("directories cannot be undone as files")
                target.unlink()
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        if mode is None:
            # Older journals did not record modes. Preserve the current mode
            # rather than applying mkstemp's private 0600 mode to user files.
            mode = stat.S_IMODE(target.stat().st_mode) if target.is_file() else 0o644
        descriptor, temporary = tempfile.mkstemp(prefix=".wright-undo-", dir=target.parent)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
            if mode is not None:
                os.chmod(temporary, mode)
            self._target(relative)
            if expected is not None and _file_token(self._read_path(relative)) != expected:
                raise ChangeJournalError("file changed before undo could write it; later edits were preserved")
            os.replace(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _record_task(self, relative: str, *, kind: str, before: bytes | None,
                     after: bytes | None, call_id: str, tool_name: str,
                     before_info: dict[str, Any] | None = None,
                     after_info: dict[str, Any] | None = None, uncertain: bool = False) -> None:
        with self._lock:
            state = self._load()
            self._record_in(state, relative, kind=kind, before=before, after=after, call_id=call_id,
                            tool_name=tool_name, before_info=before_info, after_info=after_info, uncertain=uncertain)
            self._save(state)

    def _record_in(self, state: dict[str, Any], relative: str, *, kind: str, before: bytes | None,
                   after: bytes | None, call_id: str, tool_name: str,
                   before_info: dict[str, Any] | None = None,
                   after_info: dict[str, Any] | None = None, git_head: str | None = None,
                   uncertain: bool = False) -> None:
        """Add one file's change to ``state``; the caller saves it. ``git_head`` is HEAD now, when already known."""
        self._target(relative)
        call_id = self._owner_call or call_id
        with self._lock:
            before_sha, before_ok = self._store_blob(before)
            after_sha, after_ok = self._store_blob(after)
            old = before_info or {"exists": kind != "add", "sha256": before_sha}
            new = after_info or {"exists": kind != "delete", "sha256": after_sha}
            before_sha = old.get("sha256", before_sha)
            after_sha = new.get("sha256", after_sha)
            before_ok = before_ok and (not old.get("exists", kind != "add") or before is not None)
            after_ok = after_ok and (not new.get("exists", kind != "delete") or after is not None)
            if not state.get("baseline_ready"):
                state["baseline"] = {path: info["sha256"] for path, info in self._snapshot().items()}
                state["baseline"][relative] = before_sha
                state["baseline_ready"] = True
                state["version"] = 2
            heads = state.setdefault("heads", {})
            previous = heads.get(relative)
            if git_head is None:
                git_head = self._git_head()
            recorded_head = old.get("head_commit", git_head)
            contains_committed = bool(previous and (previous.get("contains_committed_edits") or self._committed(relative, previous, old, git_head)))
            first_before = previous.get("before_sha256") if previous else before_sha
            first_exists = previous.get("before_exists", first_before is not None) if previous else old.get("exists", kind != "add")
            after_exists = new.get("exists", kind != "delete")
            effective_kind = "add" if not first_exists else "delete" if not after_exists else "modify"
            heads[relative] = {
                "path": relative, "origin": "task", "kind": effective_kind, "review": "pending",
                "reversible": bool(before_ok and after_ok and (previous is None or previous.get("reversible"))),
                "before_sha256": first_before, "after_sha256": after_sha,
                "before_exists": first_exists, "after_exists": after_exists,
                "before_mode": previous.get("before_mode") if previous else old.get("mode"),
                "after_mode": new.get("mode"),
                "binary": bool(old.get("binary") or new.get("binary") or (previous or {}).get("binary")),
                "truncated": bool(old.get("truncated") or new.get("truncated") or (previous or {}).get("truncated")),
                "recorded_head": recorded_head,
                "commit_base": (previous or {}).get("commit_base", (previous or {}).get("recorded_head", recorded_head)),
                "contains_committed_edits": contains_committed,
                "ownership_conflict": bool((previous or {}).get("ownership_conflict") or (previous and previous.get("after_sha256") != before_sha)),
                "uncertain": bool(uncertain or (previous or {}).get("uncertain")),
                "calls": [*(previous.get("calls", []) if previous else []),
                          {"call_id": call_id, "tool_name": tool_name, "after_sha256": after_sha,
                           "after_exists": after_exists, "after_mode": new.get("mode"),
                           "before_sha256": before_sha, "before_exists": old.get("exists", kind != "add"),
                           "before_mode": old.get("mode"), "head": recorded_head,
                           **({"uncertain": True} if uncertain else {})}],
            }

    def _apply_delta(self, before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]],
                     *, call_id: str, tool_name: str, uncertain: bool = False) -> list[str]:
        recorded = getattr(before, "recorded", {})
        state = self._load()
        heads = state.get("heads") or {}
        git_head = self._git_head()
        changed = False
        added: list[str] = []
        try:
            for path in sorted(set(before) | set(after)):
                old = before.get(path) or {"exists": False, "sha256": None}
                new = after.get(path) or {"exists": False, "sha256": None}
                if _file_token(old) == _file_token(new):
                    continue
                if old.get("unsupported") or new.get("unsupported"):
                    continue
                # A subagent working at the same time may have recorded this already.
                meanwhile = (heads.get(path) or {}).get("calls", [])[recorded.get(path, 0):]
                if meanwhile and _call_token(meanwhile[0], "before") == _file_token(old):
                    last = meanwhile[-1]
                    if _call_token(last, "after") == _file_token(new):
                        continue
                    old = {"exists": last.get("after_exists"), "sha256": last.get("after_sha256"), "mode": last.get("after_mode"),
                           "bytes": self._recorded_bytes(last.get("after_sha256"))}
                if not old.get("exists"):
                    added.append(path)
                self._record_in(state, path, kind="add" if not old.get("exists") else "delete" if not new.get("exists") else "modify",
                                before=old.get("bytes"), after=new.get("bytes"),
                                before_info=old, after_info=new, call_id=call_id, tool_name=tool_name, git_head=git_head,
                                uncertain=uncertain)
                changed = True
        finally:
            # One write for the command, which may have changed thousands of files.
            if changed:
                self._save(state)
        return added

    def _recorded_bytes(self, sha: str | None) -> bytes | None:
        try:
            return self._blob(sha)
        except ChangeJournalError:
            return None

    def _snapshot(self, before: dict[str, dict[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
        """Every file as it is now. Next to ``before``, files that are still the same may come without bytes."""
        if not self.execution_root.is_dir():
            raise ChangeJournalError("the execution workspace no longer exists")
        result = subprocess.run(git_command(self.execution_root, "ls-files", "--cached", "--others", "--exclude-standard",
                                            *(f"--exclude={name}/" for name in _INSTALLED_FOLDERS), "-z"), capture_output=True, check=False)
        if result.returncode == 0:
            paths = _without_marked_folders(set(filter(None, result.stdout.decode("utf-8", errors="surrogateescape").split("\0"))))
        else:
            paths = set()
            for directory, folders, files in os.walk(self.execution_root, followlinks=False):
                folders[:] = [name for name in folders if name not in _INSTALLED_FOLDERS | {".git", ".wright"}
                              and not any((Path(directory) / name / mark).exists() for mark in _FOLDER_MARKS)
                              and not (Path(directory) / name).is_symlink()]
                paths.update((Path(directory) / name).relative_to(self.execution_root).as_posix() for name in files)
        state = self._load()
        paths.update(state.get("baseline", {}))
        paths.update(state.get("heads", {}))
        head = self._git_head()
        found = known_files.scan(self.execution_root, sorted(paths), self._read_path, before=before)
        return {path: {**info, "head_commit": head} for path, info in found.items()}

    def _read_path(self, path: str) -> dict[str, Any]:
        try:
            target = self._target(path)
        except ChangeJournalError as exc:
            return {"exists": True, "sha256": None, "bytes": None, "unsupported": str(exc)}
        try:
            # Without O_BINARY, Windows drops carriage returns and stops at
            # Ctrl-Z; undo would then write back a different file.
            descriptor = os.open(target, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                                 | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
        except FileNotFoundError:
            return {"exists": False, "sha256": None, "bytes": None, "missing": True}
        except OSError as exc:
            return {"exists": True, "sha256": None, "bytes": None, "unsupported": str(exc)}
        try:
            return self._read_open(descriptor)
        except OSError as exc:
            # Windows opens a file whose contents another program has locked,
            # and refuses only the read. One such file must not stop a command.
            return {"exists": True, "sha256": None, "bytes": None, "unsupported": str(exc)}

    @staticmethod
    def _read_open(descriptor: int) -> dict[str, Any]:
        with os.fdopen(descriptor, "rb") as handle:
            metadata = os.fstat(handle.fileno())
            if not stat.S_ISREG(metadata.st_mode):
                return {"exists": True, "sha256": None, "bytes": None, "unsupported": "Only regular files support session undo."}
            digest = hashlib.sha256()
            saved = bytearray()
            binary = False
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
                if len(saved) < 8192:
                    binary = binary or b"\0" in chunk[:8192 - len(saved)]
                if len(saved) + len(chunk) <= MAX_BLOB_BYTES:
                    saved.extend(chunk)
            oversized = metadata.st_size > MAX_BLOB_BYTES
            return {"exists": True, "sha256": digest.hexdigest(), "bytes": None if oversized or binary else bytes(saved),
                    "mode": stat.S_IMODE(metadata.st_mode), "binary": binary, "truncated": oversized,
                    "size": metadata.st_size}

    def _target(self, value: str) -> Path:
        parts = _relative_parts(value)
        if not self.execution_root.is_dir():
            raise ChangeJournalError("the execution workspace no longer exists")
        target = self.execution_root.joinpath(*parts)
        current = self.execution_root
        for part in parts:
            current = current / part
            if current.is_symlink():
                raise ChangeJournalError("symbolic links do not support safe session undo")
        if target == self.execution_root:
            raise ChangeJournalError("a file path is required")
        return target

    def _relative(self, absolute: Path) -> str | None:
        try:
            absolute = absolute.expanduser().absolute()
            # macOS spells /tmp as /private/tmp after resolve(), and a user
            # may also select a symlink to the workspace itself. Find that
            # spelling of the root without resolving away any components
            # *inside* it: those must still pass _target's symlink checks.
            # Outermost-first also rejects root/loop -> root aliases inside
            # the workspace rather than treating them as another root.
            for ancestor in reversed(absolute.parents):
                if ancestor.resolve() != self.execution_root:
                    continue
                relative = absolute.relative_to(ancestor).as_posix()
                self._target(relative)
                return relative
        except (ValueError, OSError):
            pass
        return None

    def _blob(self, sha: str | None) -> bytes | None:
        if sha is None:
            return None
        if len(sha) != 64 or any(char not in "0123456789abcdef" for char in sha):
            raise ChangeJournalError("invalid stored file digest")
        blob = self.directory / "blobs" / sha
        if not blob.is_file():
            raise ChangeJournalError("stored bytes for this change are missing")
        data = blob.read_bytes()
        if _sha(data) != sha:
            raise ChangeJournalError("stored bytes failed an integrity check")
        return data

    def _store_blob(self, data: bytes | None) -> tuple[str | None, bool]:
        if data is None:
            return None, True
        sha = _sha(data)
        if len(data) > MAX_BLOB_BYTES or b"\0" in data[:8192]:
            return sha, False
        directory = self.directory / "blobs"
        directory.mkdir(parents=True, exist_ok=True)
        destination = directory / str(sha)
        if not destination.exists():
            descriptor, temporary = tempfile.mkstemp(prefix=".blob-", dir=directory)
            try:
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(data)
                os.replace(temporary, destination)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
        return sha, True

    def _patch_details(self, path: str, raw: dict[str, Any]) -> dict[str, Any]:
        details: dict[str, Any] = {"patch": "", "additions": 0, "deletions": 0,
                                   "binary": bool(raw.get("binary")), "truncated": bool(raw.get("truncated"))}
        if details["binary"] or details["truncated"]:
            details.update(unavailable=True, reason="Binary or oversized task snapshots do not support text diff or undo.")
            return details
        try:
            before = self._blob(raw.get("before_sha256")) or b""
            after = self._blob(raw.get("after_sha256")) or b""
            old_lines = before.decode("utf-8").splitlines(keepends=True)
            new_lines = after.decode("utf-8").splitlines(keepends=True)
        except UnicodeError:
            details.update(binary=True, unavailable=True, reason="This task snapshot is not UTF-8 text; text diff and undo are unavailable.")
            return details
        except ChangeJournalError as exc:
            details.update(unavailable=True, reason=str(exc))
            return details
        mode_changed = raw.get("before_mode") is not None and raw.get("after_mode") is not None and raw["before_mode"] != raw["after_mode"]
        if before == after and not mode_changed:
            return details
        diff = list(difflib.unified_diff(old_lines, new_lines,
                    fromfile=f"a/{path}" if raw.get("before_sha256") else "/dev/null",
                    tofile=f"b/{path}" if raw.get("after_sha256") else "/dev/null"))
        details["additions"] = sum(line.startswith("+") for line in diff[2:])
        details["deletions"] = sum(line.startswith("-") for line in diff[2:])
        modes = f"old mode {stat.S_IFREG | raw['before_mode']:06o}\nnew mode {stat.S_IFREG | raw['after_mode']:06o}\n" if mode_changed else ""
        patch = f"diff --git a/{path} b/{path}\n" + modes + "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n" for line in diff)
        if len(patch.encode("utf-8")) > MAX_PATCH_BYTES:
            details.update(truncated=True, unavailable=True, reason="The task patch is too large to display safely.")
        else:
            details["patch"] = patch
        return details

    def _git_head(self) -> str:
        result = subprocess.run(git_command(self.execution_root, "rev-parse", "--verify", "HEAD"), capture_output=True, check=False)
        return result.stdout.decode().strip() if result.returncode == 0 else ""

    def _committed(self, path: str, raw: dict[str, Any], info: dict[str, Any], head: str) -> bool:
        if info.get("sha256") != raw.get("after_sha256") or bool(info.get("exists")) != raw.get("after_exists", raw.get("after_sha256") is not None):
            return False
        if not head or head == raw.get("recorded_head"):
            return False
        # Windows has no executable bit, so Git keeps the one it has recorded.
        if os.name != "nt" and raw.get("after_mode") is not None and raw.get("after_sha256") is not None:
            tree = subprocess.run(git_command(self.execution_root, "ls-tree", "HEAD", "--", path), capture_output=True, check=False)
            expected_mode = b"100755" if raw["after_mode"] & 0o111 else b"100644"
            if not tree.stdout.startswith(expected_mode + b" "):
                return False
        # Revision object paths are repository-relative unless prefixed ./.
        # Pathspec-based commands above already honor the execution cwd.
        result = subprocess.run(git_command(self.execution_root, "show", f"HEAD:./{path}"), capture_output=True, check=False)
        if raw.get("after_sha256") is None or result.returncode != 0:
            return raw.get("after_sha256") is None and result.returncode != 0
        return _sha(result.stdout) == raw["after_sha256"] or self._stored_as(path, raw["after_sha256"], result.stdout)

    def _stored_as(self, path: str, sha: str, committed: bytes) -> bool:
        """Whether Git turns the task's bytes into ``committed``, as when it converts line endings."""
        try:
            data = self._blob(sha)
        except ChangeJournalError:  # binary and large files are not kept, nor converted
            return False
        ids = [subprocess.run(git_command(self.execution_root, "hash-object", "--stdin", *option), input=content, capture_output=True, check=False)
               for content, option in ((data, ("--path", path)), (committed, ()))]
        return all(item.returncode == 0 for item in ids) and ids[0].stdout == ids[1].stdout

    def _crosses_commit(self, path: str, raw: dict[str, Any], current: str) -> bool:
        """A partial/index commit may contain an earlier task write, not the
        latest after snapshot. It still makes the cumulative undo historical.
        Unrelated commits with no change to this path do not block undo.
        """
        base = raw.get("commit_base", raw.get("recorded_head"))
        if not current or base is None or base == current:
            return False
        if not base:
            result = subprocess.run(git_command(self.execution_root, "ls-tree", "HEAD", "--", path), capture_output=True, check=False)
            return result.returncode != 0 or bool(result.stdout)
        result = subprocess.run(git_command(self.execution_root, "diff", "--quiet", str(base), "HEAD", "--", path), capture_output=True, check=False)
        return result.returncode != 0

    def _revision(self, state: dict[str, Any], current: dict[str, dict[str, Any]]) -> str:
        index = subprocess.run(git_command(self.execution_root, "ls-files", "--stage", "-z"), capture_output=True, check=False)
        data = {"heads": state.get("heads", {}), "head": self._git_head(),
                "index": hashlib.sha256(index.stdout).hexdigest(),
                "files": {path: _file_token(current.get(path) or self._read_path(path)) for path in state.get("heads", {})}}
        return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=True).encode()).hexdigest()

    def _load(self) -> dict[str, Any]:
        path = self.directory / "journal.json"
        if not path.is_file():
            return {"baseline": {}, "baseline_ready": False, "heads": {}}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ChangeJournalError("the session change journal is damaged; it was not replaced") from exc
        if not isinstance(data, dict) or not isinstance(data.get("heads", {}), dict) or not isinstance(data.get("baseline", {}), dict):
            raise ChangeJournalError("invalid session change journal; it was not replaced")
        data.setdefault("baseline", {})
        data.setdefault("heads", {})
        data.setdefault("baseline_ready", False)
        return data

    def _save(self, state: dict[str, Any]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        target = self.directory / "journal.json"
        descriptor, temporary = tempfile.mkstemp(prefix=".journal-", dir=self.directory)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                # Not indented, and not json.dump: both use Python's slow encoder.
                handle.write(json.dumps(state, ensure_ascii=True) + "\n")
            os.replace(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)


def _sha(data: bytes | None) -> str | None:
    return None if data is None else hashlib.sha256(data).hexdigest()


def _relative_parts(value: str) -> tuple[str, ...]:
    relative = PurePosixPath(value)
    if not value or not relative.parts or relative.is_absolute() or ".." in relative.parts or ".git" in relative.parts or "\\" in value or "\0" in value:
        raise ChangeJournalError("invalid session change path")
    return relative.parts


def _file_token(info: dict[str, Any]) -> tuple[Any, ...]:
    return (bool(info.get("exists", not info.get("missing", False))), info.get("sha256"), info.get("mode"), info.get("unsupported"))


def _call_token(call: dict[str, Any], side: str) -> tuple[Any, ...]:
    """The ``_file_token`` of a file just before or after one recorded call."""
    if not call.get(f"{side}_exists"):
        return (False, None, None, None)
    return (True, call.get(f"{side}_sha256"), call.get(f"{side}_mode"), None)


def _block_half_renames(rows: list[dict[str, Any]]) -> None:
    """A rename is taken back at both paths or at neither, along a whole chain of renames."""
    pairs = [
        (source, target)
        for source in rows
        for call in source["tail"]
        if not call.get("after_exists", True) and call.get("before_sha256")
        for target in rows
        if any(
            other.get("call_id") == call.get("call_id") and not other.get("before_exists", True)
            and other.get("after_sha256") == call["before_sha256"]
            for other in target["tail"]
        )
    ]
    # Each pass can block a path that belongs to another pair.
    while half := [pair for pair in pairs if (pair[0]["action"] == "blocked") != (pair[1]["action"] == "blocked")]:
        for row in (row for pair in half for row in pair):
            row["reason"] = row["reason"] or "The other path of this rename cannot be restored."
            row["action"] = "blocked"


def _back_as_it_was(raw: dict[str, Any]) -> bool:
    """The task changed the file and later changed it back, so there is nothing to review or undo."""
    return (
        raw.get("before_sha256") == raw.get("after_sha256") and raw.get("before_mode") == raw.get("after_mode")
        and not raw.get("uncertain") and not raw.get("ownership_conflict")
    )


def _bring_diffs(changes: list[dict[str, Any]], diffs: Mapping[str, str]) -> None:
    opened = OpenedDiffs()
    for row in changes:
        if row.get("display_kind") != "rename" and opened.takes(diffs.get(row["path"], ""), row["additions"] + row["deletions"]):
            row["patch"] = diffs[row["path"]]


def _annotate_renames(changes: list[dict[str, Any]]) -> None:
    grouped: dict[tuple[str, str], dict[str, list[dict[str, Any]]]] = {}
    for item in changes:
        calls = item.get("calls")
        if not isinstance(calls, list) or not calls:
            continue
        call_id = str(calls[-1].get("call_id") or "")
        if item.get("kind") == "delete" and item.get("before_sha256"):
            grouped.setdefault((call_id, str(item["before_sha256"])), {"delete": [], "add": []})["delete"].append(item)
        elif item.get("kind") == "add" and item.get("after_sha256"):
            grouped.setdefault((call_id, str(item["after_sha256"])), {"delete": [], "add": []})["add"].append(item)
    for group in grouped.values():
        if len(group["delete"]) == 1 and len(group["add"]) == 1:
            source, destination = group["delete"][0], group["add"][0]
            source.update(rename_with=destination["path"], display_kind="rename", new_path=destination["path"])
            destination.update(rename_with=source["path"], display_kind="rename", old_path=source["path"])
            # One logical rename is shown as one row. Its text is unchanged,
            # and its undo owns both stored heads rather than only the new path.
            can_revert = bool(source.get("can_revert") and destination.get("can_revert"))
            conflict = source.get("state") == "conflict" or destination.get("state") == "conflict"
            unsafe = source.get("state") == "unsafe" or destination.get("state") == "unsafe"
            history = bool(source.get("history") or destination.get("history"))
            committed = bool(source.get("committed") and destination.get("committed"))
            reason = "One path of this rename was changed outside the task; both paths must be safe to undo." if conflict else source.get("reason") or destination.get("reason") or ""
            for item in (source, destination):
                item.update(additions=0, deletions=0, can_revert=can_revert, reason=reason, history=history, committed=committed)
                if conflict:
                    item["state"] = "conflict"
                elif unsafe:
                    item["state"] = "unsafe"


def _status_paths(root: Path) -> list[tuple[str, str]]:
    result = subprocess.run(git_command(root, "status", "--porcelain=v1", "--untracked-files=all", "-z"), capture_output=True, check=False)
    if result.returncode != 0:
        return []
    parts = result.stdout.decode("utf-8", errors="surrogateescape").split("\0")
    entries = []
    index = 0
    while index < len(parts):
        item = parts[index]
        index += 1
        if not item:
            continue
        status, path = item[:2], item[3:]
        if status[:1] in {"R", "C"} and index < len(parts):
            source = parts[index]
            index += 1
            entries.append(("D ", source))
        entries.append((status, path))
    return entries


def _head_from_dict(path: str, raw: dict[str, Any]) -> ChangeHead:
    return ChangeHead(path=path,
        kind=raw.get("kind") if raw.get("kind") in {"add", "modify", "delete"} else "modify",
        origin="task" if raw.get("origin") == "task" else "preexisting",
        review="accepted" if raw.get("review") == "accepted" else "pending",
        reversible=bool(raw.get("reversible")), before_sha256=raw.get("before_sha256"), after_sha256=raw.get("after_sha256"))


__all__ = ["ChangeJournalError", "SessionChangeJournal"]
