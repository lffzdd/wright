"""Concrete stores behind the ports the session and workspace services use."""

from __future__ import annotations

import shutil
from pathlib import Path

from ...core.paths import attachment_dir, request_log_dir, session_dir, task_db_path
from ...core.temp_files import delete_session_temp
from ...domain.gateway.session_links import SessionLinks
from ...domain.gateway.skills import ISkillStore
from ...domain.model.attachment import AttachmentRecord
from ...infrastructure.ipc.links import FileSessionLinks
from ...infrastructure.persistence.autonomy_store import AutonomyStore
from ...infrastructure.persistence.directory_turns import FileDirectoryTurns
from ...infrastructure.persistence.session.repository import FileSessionRepository
from ...infrastructure.storage.attachments import AttachmentStore
from ...infrastructure.storage.skills import FileSkillStore
from ...infrastructure.workspace.worktrees import WorktreeManager
from ..execution.directory import DirectoryExecutionCoordinator


def open_autonomy_store(project_root: Path, session_id: str) -> AutonomyStore:
    return AutonomyStore(task_db_path(project_root), session_id=session_id, workspace_dir=project_root)


def project_checkpoints(project_root: Path) -> FileSessionRepository:
    return FileSessionRepository(session_dir(project_root))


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


def delete_session_files(project_root: Path, session_id: str) -> None:
    """Remove what a session stored beside its checkpoint: images and request logs."""
    shutil.rmtree(AttachmentStore(attachment_dir(project_root), session_id).session_root, ignore_errors=True)
    delete_session_temp(session_id)
    (request_log_dir(project_root) / f"{session_id}.jsonl").unlink(missing_ok=True)


def project_worktrees(project_root: Path) -> WorktreeManager:
    return WorktreeManager(project_root)


def skill_store() -> ISkillStore:
    return FileSkillStore()
