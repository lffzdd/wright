"""Concrete stores behind the ports the session and workspace services use."""

from __future__ import annotations

import shutil
from pathlib import Path

from ...core.paths import (
    artifact_dir,
    attachment_dir,
    request_log_dir,
    run_session_dir,
    session_dir,
    task_db_path,
)
from ...core.temp_files import delete_session_temp
from ...domain.gateway.session_links import SessionLinks
from ...domain.gateway.skills import ISkillStore
from ...domain.model.attachment import AttachmentRecord
from ...domain.model.tool import ArtifactRef
from ...infrastructure.ipc.links import FileSessionLinks
from ...infrastructure.persistence.autonomy_store import AutonomyStore
from ...infrastructure.persistence.directory_turns import FileDirectoryTurns
from ...infrastructure.persistence.session.repository import FileSessionRepository
from ...infrastructure.storage.artifacts import ArtifactStore
from ...infrastructure.storage.attachments import AttachmentStore
from ...infrastructure.storage.skills import FileSkillStore
from ...infrastructure.workspace.agent_worktrees import GitAgentWorktrees
from ...infrastructure.workspace.project_copies import ProjectCopies
from ...infrastructure.workspace.worktrees import WorktreeManager
from ..execution.directory import DirectoryExecutionCoordinator
from ..workspace.documents import delete_documents
from .worktree_setup import WorktreeSetup


def open_autonomy_store(project_root: Path, session_id: str) -> AutonomyStore:
    return AutonomyStore(task_db_path(project_root), session_id=session_id, workspace_dir=project_root)


def project_checkpoints(project_root: Path) -> FileSessionRepository:
    return FileSessionRepository(session_dir(project_root))


def run_conversations(project_root: Path) -> FileSessionRepository:
    """What scheduled runs did, each under the id of its run. Kept apart, so they do not fill the session lists."""
    return FileSessionRepository(run_session_dir(project_root))


def project_session_links(project_root: Path) -> SessionLinks:
    return FileSessionLinks(project_root)


def directory_coordinator() -> DirectoryExecutionCoordinator:
    """Turns per execution directory, in line with every other Wright process."""
    return DirectoryExecutionCoordinator(FileDirectoryTurns())


def copy_session_attachments(
    project_root: Path, source_id: str, target_id: str,
    records: dict[str, AttachmentRecord],
) -> dict[str, AttachmentRecord]:
    """Give a forked session its own copy of the source session's images."""
    return AttachmentStore(attachment_dir(project_root), source_id).copy_to(target_id, records)


def saved_attachment_path(project_root: Path, session_id: str, record: AttachmentRecord, *, thumbnail: bool = False) -> Path:
    """Where an image of a session is kept, open or not. Raises AttachmentError when it is gone."""
    store = AttachmentStore(attachment_dir(project_root), session_id)
    return store.thumbnail_path_for(record) if thumbnail else store.path_for(record)


def saved_artifact_path(project_root: Path, ref: ArtifactRef) -> Path:
    """Where a file a tool delivered is kept. Raises FileNotFoundError when it is gone."""
    return ArtifactStore(artifact_dir(project_root)).path_for(ref)


def delete_session_files(project_root: Path, session_id: str) -> None:
    """Remove what a session stored beside its checkpoint: images, attached files and request logs."""
    shutil.rmtree(AttachmentStore(attachment_dir(project_root), session_id).session_root, ignore_errors=True)
    delete_documents(project_root, session_id)
    delete_session_temp(session_id)
    (request_log_dir(project_root) / f"{session_id}.jsonl").unlink(missing_ok=True)


def project_worktrees(project_root: Path) -> WorktreeManager:
    return WorktreeManager(project_root)


def project_copies(project_root: Path) -> ProjectCopies:
    return ProjectCopies(project_root)


def worktree_setup(project_root: Path) -> WorktreeSetup:
    return WorktreeSetup(project_root)


def agent_worktrees(project_root: Path) -> GitAgentWorktrees | None:
    """Makes directories of their own for subagents, in a Git project."""
    if not WorktreeManager(project_root).is_git:
        return None

    def setup() -> tuple[str, str]:
        found = WorktreeSetup(project_root)
        return found.command, found.status

    return GitAgentWorktrees(project_root, setup)


def skill_store() -> ISkillStore:
    return FileSkillStore()
