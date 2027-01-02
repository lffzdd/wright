"""Multi-session runtime ownership for the local Web console."""

from __future__ import annotations

import argparse
import threading
import time
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path
from typing import Any
from uuid import uuid4

from ...application.session.directory import (
    SHUTDOWN_WAIT_SECONDS,
    SessionDirectory,
    SessionDirectoryError,
)
from ...application.session_runtime.publisher import EventPublisher
from ...application.workspace.change_lock import ChangeBusyError
from ...application.workspace.changes import DiffError
from ...common.errors import coded
from ...core.logger import get_logger
from ...core.paths import project_id
from ...domain.model.session.trial import new_trial_session_id
from ...domain.model.work import Work
from ...domain.model.workspace.worktree import ArchiveResult
from ..interaction import InteractionBroker
from ..saved_handle import SavedHandle
from ..session_handle import RuntimeManagerError, SessionHandle, session_handle
from ..session_operations import AttachedHandle, run_on_session, session_operations
from ..skill_text import localized_skills

logger = get_logger(__name__)

# A session that runs in another process is left when no page has shown it for this long.
_UNWATCHED_SECONDS = 60.0


class _Watched:
    """Whether a page shows a session, or did a moment ago (it may be reloading)."""

    def __init__(self, publisher: EventPublisher) -> None:
        self._publisher = publisher
        self._seen = time.monotonic()

    def __call__(self) -> bool:
        if self._publisher.has_subscribers:
            self._seen = time.monotonic()
        return time.monotonic() - self._seen < _UNWATCHED_SECONDS


class RuntimeManager:
    """HTTP adapter over SessionDirectory.

    This object maps directory failures onto web errors. Session lifetime,
    capacity, worktrees, and ApplicationHost retention live in the directory.
    """

    def __init__(
        self,
        project_root: Path,
        *,
        capacity: int = 4,
        base_args: argparse.Namespace,
        directory: SessionDirectory | None = None,
    ) -> None:
        self.directory = directory or self._new_directory(project_root, capacity, base_args)
        self.project_root = self.directory.project_root
        self.capacity = self.directory.capacity
        self.base_args = base_args
        self._handles: dict[str, SessionHandle | AttachedHandle] = {}
        self._resume_locks: dict[tuple[Path, str], threading.Lock] = {}
        self._lock = threading.RLock()

    @staticmethod
    def _new_directory(root: Path, capacity: int, base_args: argparse.Namespace) -> SessionDirectory:
        return SessionDirectory(
            root, capacity=capacity, base_args=base_args, interface="web", operations=session_operations,
        )

    def project(self) -> dict[str, Any]:
        try:
            return self.directory.project()
        except SessionDirectoryError as exc:
            raise RuntimeManagerError(str(exc), status_code=409) from exc

    def set_model(self, session_id: str, model: str) -> dict[str, Any]:
        return self.get(session_id).set_model(model)

    def set_effort(self, session_id: str, effort: str) -> dict[str, Any]:
        return self.get(session_id).set_effort(effort)

    def blocks(self, session_id: str) -> dict[str, Any]:
        return self.get(session_id).blocks()

    def set_work(self, session_id: str, work: str | Work) -> dict[str, Any]:
        return self.get(session_id).set_work(work)

    def set_blocks(self, session_id: str, chosen: list[str] | None, works: list[str] | None = None) -> dict[str, Any]:
        return self.get(session_id).set_blocks(chosen, works)

    def set_mcp_server(self, session_id: str, name: str, enabled: bool) -> list[dict[str, Any]]:
        return self.get(session_id).set_mcp_server(name, enabled)

    def reconnect_mcp_server(self, session_id: str, name: str) -> list[dict[str, Any]]:
        return self.get(session_id).reconnect_mcp_server(name)

    def trust_mcp_server(self, session_id: str, name: str, approved: bool) -> list[dict[str, Any]]:
        return self.get(session_id).trust_mcp_server(name, approved)

    def skills(self, session_id: str) -> list[dict[str, Any]]:
        return localized_skills(self.reader(session_id, files=False).skills())

    def set_skill(self, session_id: str, skill_id: str, enabled: bool) -> list[dict[str, Any]]:
        return localized_skills(self.get(session_id).set_skill(skill_id, enabled))

    def create(
        self,
        *,
        environment: str | None = None,
        branch: str = "",
        model: str | None = None,
        work: str = "",
        blocks: list[str] | None = None,
        works: list[str] | None = None,
        prompt: str | None = None,
        resume: str | None = None,
        continue_latest: bool = False,
        client_request_id: str | None = None,
        command_id: str | None = None,
        references: list[dict[str, Any]] | None = None,
        attachment_ids: list[str] | None = None,
        document_ids: list[str] | None = None,
        interaction_mode: str | None = None,
        permission_mode: str | None = None,
        execution_mode: str | None = None,
        trial: bool = False,
    ) -> SessionHandle | AttachedHandle:
        return self._open_on(
            self.directory,
            environment=environment,
            branch=branch,
            model=model,
            work=work,
            blocks=blocks,
            works=works,
            prompt=prompt,
            resume=resume,
            continue_latest=continue_latest,
            client_request_id=client_request_id,
            command_id=command_id,
            references=references,
            attachment_ids=attachment_ids,
            document_ids=document_ids,
            interaction_mode=interaction_mode,
            permission_mode=permission_mode,
            execution_mode=execution_mode,
            trial=trial,
        )

    def _open_on(self, directory: SessionDirectory, **fields: Any) -> SessionHandle | AttachedHandle:
        """Attach repeated browser resumes to the same conversation.

        Tabs can send from an old history preview after another tab has resumed
        it. Serialize that attachment before the directory's capacity/eviction
        path; an already open session needs neither a new runtime nor a slot.
        """
        resume = str(fields.get("resume") or "").strip()
        with self._lock:
            lock = self._resume_locks.setdefault(
                (directory.project_root, resume), threading.Lock(),
            ) if resume else nullcontext()
        with lock:
            with self._lock:
                existing = self._handles.get(resume) if resume else None
            if existing is not None and not existing.closed:
                if getattr(existing, "owner", None) is not directory:
                    raise RuntimeManagerError("session belongs to a different project", status_code=409)
                existing.submit_error = None
                if fields.get("prompt") or fields.get("references") or fields.get("attachment_ids") or fields.get("document_ids"):
                    try:
                        existing.submit(
                            fields.get("prompt") or "", fields.get("command_id") or uuid4().hex,
                            fields.get("attachment_ids"), fields.get("document_ids"), fields.get("references"),
                        )
                    except RuntimeManagerError as exc:
                        existing.submit_error = str(exc)
                return existing
            return self._open_once(directory, **fields)

    def _open_once(
        self,
        directory: SessionDirectory,
        *,
        environment: str | None,
        model: str | None,
        prompt: str | None,
        resume: str | None,
        continue_latest: bool = False,
        client_request_id: str | None = None,
        command_id: str | None = None,
        references: list[dict[str, Any]] | None = None,
        attachment_ids: list[str] | None = None,
        document_ids: list[str] | None = None,
        interaction_mode: str | None = None,
        permission_mode: str | None = None,
        execution_mode: str | None = None,
        branch: str = "",
        work: str = "",
        blocks: list[str] | None = None,
        works: list[str] | None = None,
        trial: bool = False,
    ) -> SessionHandle | AttachedHandle:
        if trial:
            directory.forget_trials()
        session_id = resume or (new_trial_session_id() if trial else uuid4().hex[:12])
        publisher = EventPublisher(
            project_id=project_id(directory.project_root), session_id=session_id,
        )
        broker = InteractionBroker(publisher)
        try:
            opened = directory.open(
                environment=environment,
                branch=branch,
                model=model,
                resume=resume,
                continue_latest=continue_latest,
                interaction_broker=broker,
                publisher=publisher,
                session_id=None if resume or continue_latest else session_id,
                client_request_id=client_request_id,
                wanted=_Watched(publisher),
                shown=lambda: publisher.has_subscribers,
            )
        except SessionDirectoryError as exc:
            broker.close()
            publisher.close()
            if exc.kind == "not_found":
                status = 404
            elif exc.kind in ("history_only", "config", "no_model"):
                status = 409
            else:
                status = None
            raise RuntimeManagerError(str(exc), status_code=status) from exc
        except Exception:
            broker.close()
            publisher.close()
            raise
        if opened.publisher is not publisher:
            broker.close()
            publisher.close()
        handle = AttachedHandle(opened) if getattr(opened, "attached", False) else session_handle(opened)
        handle.owner = directory
        handle.submit_error = None
        with self._lock:
            self._handles[handle.session_id] = handle
        if work and not resume and not continue_latest:
            try:
                handle.set_work(work)
                if model:
                    handle.set_model(model)
            except RuntimeManagerError as exc:
                handle.submit_error = str(exc)
        if (blocks is not None or works is not None) and not resume and not continue_latest:
            try:
                handle.set_blocks(blocks, works)
            except RuntimeManagerError as exc:
                handle.submit_error = str(exc)
        if (interaction_mode or permission_mode or execution_mode) and not resume and not continue_latest:
            try:
                handle.set_execution_policy(
                    interaction_mode=interaction_mode,
                    permission_mode=permission_mode,
                    execution_mode=execution_mode,
                )
            except RuntimeManagerError as exc:
                handle.submit_error = str(exc)
        has_turn = bool((prompt and prompt.strip()) or references or attachment_ids or document_ids)
        if has_turn and handle.submit_error is None:
            try:
                handle.submit(
                    prompt or "",
                    command_id or uuid4().hex,
                    attachment_ids,
                    document_ids,
                    references,
                )
            except RuntimeManagerError as exc:
                handle.submit_error = str(exc)
        return handle

    def get(self, session_id: str) -> SessionHandle | AttachedHandle:
        with self._lock:
            handle = self._handles.get(session_id)
        if handle is None or handle.closed:
            handle = self._join_elsewhere(session_id)
        if handle is None:
            raise coded(
                RuntimeManagerError("session not found", status_code=404),
                "error.session_not_found", session_id=session_id,
            )
        return handle

    def _join_elsewhere(self, session_id: str) -> SessionHandle | AttachedHandle | None:
        """Pages use a session another process runs like any open one, without resuming it first."""
        with self._lock:
            directories = [self.directory, *getattr(self, "_directories", {}).values()]
        for directory in directories:
            if directory.runs_elsewhere(session_id):
                return self._open_on(directory, environment=None, model=None, prompt=None, resume=session_id)
        return None

    def reader(self, session_id: str, *, files: bool = True) -> SessionHandle | AttachedHandle | SavedHandle:
        """A session to look at. One that does not run is read from what is saved of it, and stays closed."""
        try:
            return self.get(session_id)
        except RuntimeManagerError as exc:
            if exc.status_code != 404:
                raise
            missing = exc
        for directory in self._read_directories():
            try:
                return SavedHandle(directory.saved_session(session_id, files=files))
            except SessionDirectoryError as exc:
                if exc.kind != "not_found":
                    raise RuntimeManagerError(str(exc), status_code=409) from exc
        raise missing

    def _read_directories(self) -> list[SessionDirectory]:
        with self._lock:
            known = [self.directory, *getattr(self, "_directories", {}).values()]
        return list(dict.fromkeys([self._ui_directory(), *known]))

    def session_file(self, session_id: str, kind: str, file_id: str) -> dict[str, Any]:
        """An image or a tool's file, also of a session that is only looked at and not open."""
        try:
            handle = self.get(session_id)
        except RuntimeManagerError as exc:
            if exc.status_code != 404:
                raise
        else:
            return run_on_session(handle, kind, file_id)
        for directory in self._read_directories():
            try:
                return directory.saved_file(session_id, kind, file_id)
            except SessionDirectoryError:
                continue
        raise RuntimeManagerError("file not found in this session", status_code=404)

    def run_history(self, run_id: str) -> dict[str, Any]:
        try:
            return self.directory.run_history(run_id)
        except SessionDirectoryError as exc:
            status = 404 if exc.kind == "not_found" else None
            raise RuntimeManagerError(str(exc), status_code=status) from exc

    def _owned_sessions(self, directory: SessionDirectory, *, archived: bool = False) -> list[dict[str, Any]]:
        return [{
            **item, "project_id": project_id(directory.project_root),
            "project_root": str(directory.project_root),
        } for item in directory.list_sessions(archived=archived)]

    def list_sessions(self, *, all_projects: bool = False, archived: bool = False) -> list[dict[str, Any]]:
        directories = [self.directory]
        if all_projects:
            for item in self.workspaces()["projects"]:
                if item.get("exists") is False or item["project_id"] == project_id(self.project_root):
                    continue
                directories.append(self._directory_for(item["project_id"]))
        return [item for directory in directories for item in self._owned_sessions(directory, archived=archived)]

    def close(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            handle = self._handles.get(session_id)
        directory = getattr(handle, "owner", None) or self._ui_directory()
        if handle is None:
            return directory.close(session_id)
        summary = directory.close(session_id)
        if handle.closed:
            with self._lock:
                self._handles.pop(session_id, None)
        return summary

    def archive(self, session_id: str, *, registered_id: str | None = None) -> ArchiveResult:
        return self._release(session_id, registered_id, SessionDirectory.archive)

    def finish(self, session_id: str) -> ArchiveResult:
        """Archive a session whose branch is merged, with its worktree and branch."""
        handle = self.get(session_id)
        try:
            merged = run_on_session(handle, "merged_commit")
        except DiffError as exc:
            raise RuntimeManagerError(str(exc), status_code=409) from exc
        if not merged:
            raise coded(RuntimeManagerError("the branch is not merged yet", status_code=409), "error.not_merged")
        try:
            run_on_session(handle, "update_base")
        except (DiffError, ChangeBusyError) as exc:
            # Only a convenience: the merge itself is done.
            logger.warning("the local base branch was not updated: %s", exc)
        return self._release(session_id, None, lambda directory, target: directory.archive(target, merged=merged))

    def delete(self, session_id: str, *, registered_id: str | None = None) -> ArchiveResult:
        return self._release(session_id, registered_id, SessionDirectory.delete)

    def unarchive(self, session_id: str, *, registered_id: str | None = None) -> None:
        directory = self._directory_for(registered_id) if registered_id else self._ui_directory()
        try:
            directory.unarchive(session_id)
        except SessionDirectoryError as exc:
            raise RuntimeManagerError(str(exc), status_code=404) from exc

    def _release(
        self, session_id: str, registered_id: str | None,
        action: Callable[[SessionDirectory, str], ArchiveResult],
    ) -> ArchiveResult:
        """Archive or delete; both close the session and give back its worktree."""
        with self._lock:
            handle = self._handles.get(session_id)
        directory = self._directory_for(registered_id) if registered_id else getattr(handle, "owner", None) or self._ui_directory()
        try:
            return action(directory, session_id)
        except SessionDirectoryError as exc:
            status = 404 if exc.kind == "not_found" else None
            raise RuntimeManagerError(str(exc), status_code=status) from exc
        finally:
            with self._lock:
                handle = self._handles.get(session_id)
                if handle is not None and handle.closed:
                    self._handles.pop(session_id, None)

    def shutdown(self) -> None:
        with self._lock:
            self._handles.clear()
            extras = list(getattr(self, "_directories", {}).values())
            self._directories = {}
        # Closing sessions may each wait for a model: overlap the waits, across projects too.
        directories = [*extras, self.directory]
        for directory in directories:
            directory.begin_shutdown()
        deadline = time.monotonic() + SHUTDOWN_WAIT_SECONDS
        for directory in directories:
            directory.shutdown(deadline=deadline)

    def working_sessions(self) -> list[dict[str, str]]:
        """The sessions this console runs that are not done."""
        with self._lock:
            directories = {id(item): item for item in (self.directory, *getattr(self, "_directories", {}).values())}
        return [item for directory in directories.values() for item in directory.working_sessions()]

    def resume_interrupted(self, sessions: list[dict[str, str]]) -> None:
        """Open what another process was working on when it was cut off: its goal, loop and queue then go on."""
        def reopen() -> None:
            for item in sessions:
                try:
                    project = self.register_workspace(item["project_root"])
                    self.create_in_workspace(
                        str(project["project_id"]), resume=item["session_id"], environment=None, model=None, prompt=None,
                    )
                except Exception as exc:
                    logger.warning("session %s could not be continued: %s", item["session_id"], exc)

        threading.Thread(target=reopen, name="wright-resume", daemon=True).start()

    def has_schedules(self) -> bool:
        """Whether something is planned in any listed project."""
        for item in self.workspaces()["projects"]:
            if item.get("exists") is not False and self._directory_for(str(item["project_id"])).has_schedules():
                return True
        return False

    def run_schedules(self, registered_id: str | None = None) -> None:
        """Run the schedules of one listed project, or of all, in the background: starting a host takes a moment."""
        def start() -> None:
            ids = [registered_id] if registered_id else [
                item["project_id"] for item in self.workspaces()["projects"] if item.get("exists") is not False
            ]
            for project in ids:
                try:
                    self._directory_for(project).run_schedules()
                except Exception as exc:
                    logger.warning("the schedules of project %s do not run: %s", project, exc)

        threading.Thread(target=start, name="wright-schedules", daemon=True).start()

    def _catalog(self):
        from ...application.workspace.catalog import WorkspaceCatalog

        catalog = getattr(self, "_workspace_catalog", None)
        if catalog is None:
            catalog = WorkspaceCatalog()
            self._workspace_catalog = catalog
            # Once: the person may take the project off the list while the console runs.
            if self.project_root.is_dir():
                catalog.open(self.project_root)
        return catalog

    def workspaces(self) -> dict[str, Any]:
        return self._catalog().list_projects()

    def register_workspace(self, root: str) -> dict[str, Any]:
        from ...application.workspace.catalog import WorkspaceCatalogError

        try:
            return self._catalog().register(Path(root))
        except WorkspaceCatalogError as exc:
            raise RuntimeManagerError(str(exc), status_code=400) from exc

    def register_chat(self) -> dict[str, Any]:
        return self._catalog().register_chat()

    def unregister_workspace(self, project_id: str) -> dict[str, Any]:
        from ...application.workspace.catalog import WorkspaceCatalogError

        try:
            return self._catalog().unregister(project_id)
        except WorkspaceCatalogError as exc:
            raise RuntimeManagerError(str(exc), status_code=404) from exc

    def select_workspace(self, project_id: str) -> dict[str, Any]:
        """Record the UI selection. Open sessions keep their execution roots."""

        from ...application.workspace.catalog import WorkspaceCatalogError

        try:
            selected = self._catalog().select(project_id)
        except WorkspaceCatalogError as exc:
            raise RuntimeManagerError(str(exc), status_code=404) from exc
        return {**selected, "running_sessions_unchanged": True}

    def project_root_for(self, registered_id: str) -> Path:
        """The directory of a listed project, or of the one this console was started in."""
        from ...application.workspace.catalog import WorkspaceCatalogError

        if registered_id == project_id(self.project_root):
            return self.project_root
        try:
            return Path(str(self._catalog().get(registered_id)["root"]))
        except WorkspaceCatalogError as exc:
            raise RuntimeManagerError(str(exc), status_code=404) from exc

    def _directory_for(self, registered_id: str) -> SessionDirectory:
        if registered_id == project_id(self.project_root):
            return self.directory
        root = self.project_root_for(registered_id)
        with self._lock:
            directories = getattr(self, "_directories", None)
            if directories is None:
                directories = {}
                self._directories = directories
            found = directories.get(registered_id)
            if found is None:
                try:
                    found = self._new_directory(root, self.capacity, self.base_args)
                except SessionDirectoryError as exc:
                    raise RuntimeManagerError(str(exc), status_code=409) from exc
                directories[registered_id] = found
            return found

    def sessions_of(self, registered_id: str) -> SessionDirectory:
        """The sessions of a project; of the one the page has open without an id."""
        return self._directory_for(registered_id) if registered_id else self._ui_directory()

    def _ui_directory(self) -> SessionDirectory:
        selected = self.workspaces().get("selected_project_id")
        if isinstance(selected, str) and selected:
            return self._directory_for(selected)
        return self.directory

    def workspace_sessions(self, registered_id: str) -> list[dict[str, Any]]:
        return self._owned_sessions(self._directory_for(registered_id))

    def subagent_timeline(
        self, session_id: str, task_id: str, *, registered_id: str | None = None,
    ) -> dict[str, Any]:
        """A subagent's timeline: from the open session if there is one, else from its checkpoint."""
        with self._lock:
            handle = self._handles.get(session_id)
        if handle is not None and not handle.closed:
            return handle.subagent_timeline(task_id)
        directories = [self._directory_for(registered_id)] if registered_id else [self._ui_directory(), self.directory]
        error: SessionDirectoryError | None = None
        for directory in directories:
            try:
                return directory.subagent_timeline(session_id, task_id)
            except SessionDirectoryError as exc:
                error = exc
        raise RuntimeManagerError(str(error), status_code=404) from error

    def preview(self, session_id: str, *, registered_id: str | None = None) -> dict[str, Any]:
        if registered_id:
            try:
                result = self._directory_for(registered_id).preview(session_id)
                result["session"]["project_id"] = registered_id
                return result
            except SessionDirectoryError as exc:
                raise RuntimeManagerError(str(exc), status_code=404 if exc.kind == "not_found" else 409) from exc
        try:
            result = self._ui_directory().preview(session_id)
        except SessionDirectoryError as exc:
            try:
                result = self.directory.preview(session_id)
            except SessionDirectoryError:
                status = 404 if exc.kind == "not_found" else None
                raise RuntimeManagerError(str(exc), status_code=status) from exc
        result["session"]["project_id"] = project_id(Path(result["session"]["project_root"]))
        return result

    def read_root(
        self, session_id: str, *, registered_id: str | None = None,
    ) -> tuple[Path, SessionDirectory]:
        """Execution directory and owner for read-only file access.

        A live session reads through its runtime. A saved one reads its
        verified original directory without being resumed.
        """
        with self._lock:
            handle = self._handles.get(session_id)
        if handle is not None and not handle.closed:
            root = Path(handle.runtime.session_state.workspace_dir)
            return root, getattr(handle, "owner", None) or self.directory
        if registered_id:
            candidates = [self._directory_for(registered_id)]
        else:
            candidates = [self._ui_directory(), self.directory]
        first: SessionDirectoryError | None = None
        for directory in dict.fromkeys(candidates):
            try:
                return directory.read_root(session_id), directory
            except SessionDirectoryError as exc:
                if exc.kind != "not_found":
                    raise RuntimeManagerError(str(exc), status_code=409) from exc
                first = first or exc
        raise RuntimeManagerError(str(first or "session not found"), status_code=404) from first

    def session_hooks(self) -> list[tuple[Any, ...]]:
        """The lifecycle hooks each session running in this console loaded when it was opened."""
        with self._lock:
            handles = [item for item in self._handles.values() if isinstance(item, SessionHandle) and not item.closed]
        loaded = [getattr(getattr(item.runtime, "lifecycle", None), "loaded_hooks", None) for item in handles]
        return [hooks for hooks in loaded if hooks is not None]

    def relabel(self, session_id: str, label: str, *, registered_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            handle = self._handles.get(session_id)
        directory = self._directory_for(registered_id) if registered_id else getattr(handle, "owner", None) or self._ui_directory()
        try:
            return directory.relabel(session_id, label)
        except SessionDirectoryError as exc:
            status = 404 if exc.kind == "not_found" else 400
            raise RuntimeManagerError(str(exc), status_code=status) from exc

    def fork(self, session_id: str, message_id: str | None = None) -> SessionHandle | AttachedHandle:
        """Copy a session's history into a new session and open it."""
        with self._lock:
            handle = self._handles.get(session_id)
        directory = getattr(handle, "owner", None) or self._ui_directory()
        try:
            fork_id = directory.fork(session_id, message_id)
        except SessionDirectoryError as exc:
            status = {"not_found": 404, "conflict": 409}.get(exc.kind, 400)
            raise RuntimeManagerError(str(exc), status_code=status) from exc
        return self._open_on(
            directory, environment=None, model=None, prompt=None, resume=fork_id,
            continue_latest=False, client_request_id=None, command_id=None,
            references=None, attachment_ids=None, document_ids=None,
            interaction_mode=None, permission_mode=None, execution_mode=None,
        )

    def move(self, session_id: str, environment: str, *, carry: bool = True) -> SessionHandle | AttachedHandle:
        """Let a session go on in the project checkout or in a worktree, and open it there."""
        directory = self._owning_directory(session_id)
        try:
            directory.move(session_id, environment, carry=carry)
        except SessionDirectoryError as exc:
            raise RuntimeManagerError(str(exc), status_code=404 if exc.kind == "not_found" else 409) from exc
        return self._open_on(directory, environment=None, model=None, prompt=None, resume=session_id)

    def branches(self, registered_id: str) -> list[dict[str, object]]:
        return self._directory_for(registered_id).branches()

    def switch_branch(self, registered_id: str, branch: str, *, create: bool = False) -> str:
        """Give a project checkout another branch; refuses while somebody works there."""
        try:
            return self._directory_for(registered_id).switch_branch(branch, create=create)
        except SessionDirectoryError as exc:
            raise RuntimeManagerError(str(exc), status_code=409) from exc

    def _owning_directory(self, session_id: str) -> SessionDirectory:
        with self._lock:
            handle = self._handles.get(session_id)
        return getattr(handle, "owner", None) or self._ui_directory()

    def side_sessions(self, session_id: str) -> list[dict[str, Any]]:
        return self._owning_directory(session_id).side_sessions(session_id)

    def open_side(self, session_id: str, side_id: str) -> SessionHandle | AttachedHandle:
        """A side conversation of a session, started when there is none under this id yet."""
        directory = self._owning_directory(session_id)
        try:
            directory.side_session(session_id, side_id)
        except SessionDirectoryError as exc:
            raise RuntimeManagerError(str(exc), status_code=404 if exc.kind == "not_found" else 409) from exc
        return self._open_on(directory, environment=None, model=None, prompt=None, resume=side_id)

    def leave_side(self, session_id: str, side_id: str) -> None:
        self._end_side(session_id, side_id, SessionDirectory.leave_side)

    def delete_side(self, session_id: str, side_id: str) -> None:
        self._end_side(session_id, side_id, SessionDirectory.delete_side)

    def _end_side(self, session_id: str, side_id: str, action: Callable[[SessionDirectory, str, str], None]) -> None:
        try:
            action(self._owning_directory(session_id), session_id, side_id)
        except SessionDirectoryError as exc:
            raise RuntimeManagerError(str(exc), status_code=404 if exc.kind == "not_found" else 409) from exc
        with self._lock:
            handle = self._handles.get(side_id)
            if handle is not None and handle.closed:
                self._handles.pop(side_id, None)

    def can_open_run(self, registered_id: str, run_id: str) -> bool:
        return self._directory_for(registered_id).can_open_run(run_id)

    def search_references(self, query: str) -> list[dict[str, Any]]:
        return self.directory.search_references(query)

    def create_in_workspace(self, registered_id: str, **fields: Any) -> SessionHandle | AttachedHandle:
        directory = self._directory_for(registered_id)
        return self._open_on(directory, **fields)


__all__ = ["RuntimeManager", "RuntimeManagerError", "SessionHandle"]
