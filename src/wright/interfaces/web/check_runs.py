"""Asks a work its test questions again: each in a conversation of its own that is deleted after.

A work that changes files or runs commands does so in a copy of the project, which goes with the conversation. Where
there can be none, and for every other work, the conversation may only read.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Mapping, Sequence
from typing import Any
from uuid import uuid4

from ...application.composition.work_checks import WorkChecks, answer_of, made_of
from ...application.session.directory import SessionDirectory, SessionDirectoryError
from ...application.session_runtime.publisher import EventPublisher
from ...core.logger import get_logger
from ...core.paths import project_id
from ...domain.model.blocks import COMMANDS, EDITING
from ...domain.model.session.trial import new_check_session_id
from ...domain.model.work import DEFAULT_WORK, Work, draft_snapshot
from ...domain.model.workspace.copy import ProjectCopyError
from ..refusing import RefusingHub
from ..run_report import report_runs

logger = get_logger(__name__)

_AT_ONCE = 3
_MAX_SECONDS = 300
_POLL_SECONDS = 0.1
# A turn may be followed by one that the agent started itself.
_SETTLE_SECONDS = 0.3
_MAX_REFUSED = 10
_ENDED = frozenset({"completed", "failed", "cancelled", "unknown"})
# They only show the user something, so nothing is missing from the answer without them.
_ONLY_SHOWN = frozenset({"suggest_blocks", "suggest_instructions", "suggest_preset", "update_plan"})


def _not_done(state: Any, hub: RefusingHub) -> list[dict[str, str]]:
    """What the work wanted to do and could not, each thing once."""
    found = [{"tool": item["tool"], "subject": item["subject"]} for item in hub.refused]
    for record in state.tool_executions.values():
        data = getattr(record.result, "data", None)
        if record.call.name in _ONLY_SHOWN or not isinstance(data, dict) or data.get("reason_code") != "permission.ask_denied":
            continue
        given = record.call.arguments or {}
        subject = next((given[key] for key in ("command", "file", "url", "task", "name") if given.get(key)), "")
        found.append({"tool": record.call.name, "subject": str(subject)[:200]})
    return [item for place, item in enumerate(found) if item not in found[:place]][:_MAX_REFUSED]


class CheckRuns:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._places = threading.Semaphore(_AT_ONCE)
        self._running: dict[tuple[str, str], tuple[threading.Event, bool]] = {}

    def states(self, work_id: str) -> dict[str, str]:
        with self._lock:
            return {
                check: "running" if started else "waiting"
                for (work, check), (_, started) in self._running.items() if work == work_id
            }

    def start(
        self, work_id: str, check_ids: Sequence[str], directory: SessionDirectory, draft: Work | None = None,
    ) -> None:
        """``draft``: the work as it stands on the workbench, unsaved."""
        for check in WorkChecks().list(work_id):
            key = (work_id, check["id"])
            if check_ids and check["id"] not in check_ids:
                continue
            with self._lock:
                if key in self._running:
                    continue
                stop = threading.Event()
                self._running[key] = (stop, False)
            threading.Thread(
                target=self._run, args=(key, check, directory, stop, draft), name=f"check-{check['id']}", daemon=True,
            ).start()

    def stop(self, work_id: str) -> None:
        with self._lock:
            for (work, _), (stop, _) in self._running.items():
                if work == work_id:
                    stop.set()

    def _run(
        self, key: tuple[str, str], check: Mapping[str, Any], directory: SessionDirectory, stop: threading.Event,
        draft: Work | None,
    ) -> None:
        work_id, check_id = key
        try:
            with self._places:
                if stop.is_set():
                    return
                with self._lock:
                    self._running[key] = (stop, True)
                answer, error = _ask(work_id, check, directory, stop, draft)
            if stop.is_set():
                return
            if answer is None:
                WorkChecks().failed(work_id, check_id, error)
            else:
                WorkChecks().answered(work_id, check_id, answer)
        except Exception as exc:  # The question says what went wrong; the others go on.
            logger.warning("a test question of %s could not be asked", work_id, exc_info=True)
            WorkChecks().failed(work_id, check_id, str(exc))
        finally:
            with self._lock:
                self._running.pop(key, None)


def _ask(
    work_id: str, check: Mapping[str, Any], directory: SessionDirectory, stop: threading.Event,
    draft: Work | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """The answer, or None and why there is none."""
    session_id, hub, began = new_check_session_id(), RefusingHub(), time.monotonic()
    made = made_of(work_id, directory.project_root, draft and draft_snapshot(draft))
    try:
        opened, read_only = _open(
            directory, session_id, hub, apart=bool({EDITING, COMMANDS} & set(made["blocks"])), start=check.get("start"),
        )
        service, state = opened.service, opened.runtime.session_state
        if draft or work_id != DEFAULT_WORK:
            service.set_work(draft or work_id)
        in_copy = state.environment == "copy" and not read_only
        if in_copy:
            # The sandbox keeps commands to the copy, so there is no running them without it.
            service.set_execution_policy(interaction_mode="agent", permission_mode="acceptEdits", execution_mode="sandbox")
        else:
            # The ceiling holds whatever the user's rules and mode allow.
            service.set_execution_policy(interaction_mode="ask")
        service.publisher.add_listener(hub.on_event)
        command_id = uuid4().hex
        service.submit(check["prompt"], command_id)
        late = _wait(service, command_id, began, stop)
        runs = list(state.runs.values())
        report = report_runs(state, runs, state.turns, {})
        if late:
            return None, f"no answer within {_MAX_SECONDS // 60} minutes"
        if report["status"] != "completed":
            return None, report["error"] or report["status"]
        # As the line below a turn counts, so that an answer from the workbench compares: without helper requests.
        tokens = sum(run.usage.get(name, 0) for run in runs for name in ("prompt_tokens", "completion_tokens"))
        return answer_of(
            report["answer"], made, tokens=tokens,
            seconds=round(time.monotonic() - began, 1), model=report["model"], refused=_not_done(state, hub),
            project=directory.project_root.name, read_only=read_only,
            changes=directory.copies.changes(opened.runtime.project_context) if in_copy else [],
        ), ""
    finally:
        _forget(directory, session_id)


def _open(
    directory: SessionDirectory, session_id: str, hub: RefusingHub, *, apart: bool, start: Mapping[str, Any] | None,
) -> tuple[Any, str]:
    """The conversation, and why it may only read although the work does more."""
    project, copy, why = project_id(directory.project_root), None, ""
    if apart:
        # The files are those of one project; elsewhere the question starts from what is there.
        files = start["files"] if start and start["project_id"] == project else {}
        try:
            copy = directory.copies.create(session_id, files)
        except ProjectCopyError as exc:
            logger.info("a test question is asked without a copy of the project: %s", exc)
            why = exc.reason
    opened = directory.open(
        session_id=session_id, interaction_broker=hub, copy=copy, publisher=EventPublisher(project_id=project, session_id=session_id),
    )
    # Hooks are programs of the user's that run outside the sandbox, and may do anything after an edit or a command.
    return opened, "hooks" if copy is not None and opened.runtime.lifecycle.has_hooks else why


def _wait(service: Any, command_id: str, began: float, stop: threading.Event) -> bool:
    """Until it has answered; True when that took too long."""
    idle_since = None
    while True:
        late = time.monotonic() - began > _MAX_SECONDS
        if late or stop.is_set():
            service.stop_all()
            return late
        now = time.monotonic()
        done = service.command_status(command_id).get("status") in _ENDED and service.is_finished()
        if not done:
            idle_since = None
        elif idle_since is None:
            idle_since = now
        elif now - idle_since > _SETTLE_SECONDS:
            return False
        time.sleep(_POLL_SECONDS)


def _forget(directory: SessionDirectory, session_id: str) -> None:
    try:
        directory.close(session_id)
        directory.delete(session_id)
    except SessionDirectoryError as exc:  # Deleted with the other trials next time.
        logger.info("could not delete the conversation of a test question: %s", exc)
    directory.copies.remove(session_id)  # still there when the conversation could not be opened


__all__ = ["CheckRuns"]
