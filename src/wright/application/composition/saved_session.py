"""What a session holds while it does not run, with the services that can read it. Nothing is started."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...core.paths import request_log_dir
from ...domain.gateway.publisher import PullRequests
from ...domain.gateway.skills import ISkillCatalog
from ...domain.model.session import Session
from ...domain.model.workspace.project import ProjectContext
from ...infrastructure.persistence.request_log import FileRequestLog
from ...infrastructure.publishing import GitHubPullRequests
from ...infrastructure.runtime.sandbox import LocalSandboxControl
from ..permission.service import PermissionService
from .capabilities import local_permission_service
from .settings import skill_switches


@dataclass(frozen=True)
class SavedRuntime:
    """The parts of ``WrightRuntime`` that looking at a session needs."""

    session_state: Session
    # None where its directory is not looked at, which may be gone.
    project_context: ProjectContext | None
    permissions: PermissionService
    sandbox_control: Any
    pull_requests: PullRequests
    skills: ISkillCatalog
    request_log: FileRequestLog


def saved_runtime(session: Session, project_root: Path, context: ProjectContext | None) -> SavedRuntime:
    return SavedRuntime(
        session, context, local_permission_service(project_root), LocalSandboxControl(), GitHubPullRequests(),
        skill_switches(project_root), FileRequestLog(request_log_dir(project_root) / f"{session.session_id}.jsonl"),
    )


__all__ = ["SavedRuntime", "saved_runtime"]
