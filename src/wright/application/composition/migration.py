"""Taking over from the coding agents that Wright can read."""

from __future__ import annotations

from pathlib import Path

from ...core.paths import (
    imports_path,
    user_agents_dir,
    user_instructions_path,
    user_skills_dir,
    wright_home,
)
from ...domain.model.llm.model_adapters import process_model_name
from ...domain.model.session import Session
from ...infrastructure.migration.claude_code import ClaudeCode
from ...infrastructure.migration.codex import Codex
from ..migration.service import Migration, Places
from ..workspace.catalog import WorkspaceCatalog
from .settings import (
    load_settings,
    mcp_config_service,
    permission_defaults,
    settings_service,
)
from .stores import project_checkpoints


def _save(session: Session, changed_at: float) -> None:
    """With the model and the modes that a new session would start with there."""
    settings = load_settings(session.workspace_dir)
    session.model_name = process_model_name(None, settings.llm.model) or None
    session.execution_mode = settings.sandbox.default_execution
    session.authorization.set_modes(
        permission_mode=permission_defaults(session.workspace_dir).describe()["mode"], interaction_mode="agent",
    )
    project_checkpoints(session.workspace_dir).save_dated(session, changed_at)
    WorkspaceCatalog().register(session.workspace_dir)


def migration(project_root: Path | None) -> Migration:
    settings = settings_service(None)
    return Migration(
        (ClaudeCode(), Codex()),
        Places(wright_home(), user_instructions_path(), user_skills_dir(), user_agents_dir(), imports_path()),
        project=project_root, permissions=permission_defaults(project_root), servers=mcp_config_service(None),
        hooks_config=lambda: str(settings.load().hooks.config or ""),
        set_hooks_config=lambda path: settings.update("user", "hooks.config", path),
        save_session=_save, session_changed=lambda root, identity: project_checkpoints(root).changed_at(identity),
    )


__all__ = ["migration"]
