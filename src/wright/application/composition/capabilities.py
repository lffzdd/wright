"""Local runtime implementations behind the tool capability boundary."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ...core.logger import get_logger
from ...core.paths import copies_dir
from ...domain.gateway.runtime_types import CodeAnswer, CodeProblem, CodeQuery
from ...domain.model.session import Session
from ...domain.model.tool_definition import Tool
from ...infrastructure.config.permission_store import FilePermissionRepository
from ...infrastructure.language.pool import can_look_up, language_servers
from ...infrastructure.publishing import GitPublisher
from ...infrastructure.runtime import AuthorizedExecution, LocalExecutionBackend
from ...infrastructure.runtime.network import AuthorizedNetwork
from ...infrastructure.runtime.sandbox import egress_mode
from ...infrastructure.tools.file.code_lookup import code_lookup_tool
from ..permission.service import PermissionService
from ..tool_execution import capabilities as _capabilities
from ..tool_execution.capabilities import CapabilityAssembly
from .plugins import plugin_language_servers
from .settings import (
    TemporaryRoots,
    check_edits,
    sandbox_cache_limit,
    sandbox_egress,
    sandbox_local_servers,
    sandbox_network_policy,
    sandbox_package_registries,
)

logger = get_logger(__name__)


def _check_edit(*arguments: Any, **options: Any) -> list[tuple[Path, CodeProblem]]:
    if not check_edits():
        return []
    return language_servers.check_edit(*arguments, of_plugins=plugin_language_servers(), **options)


def _look_up_code(query: CodeQuery, **options: Any) -> CodeAnswer:
    return language_servers.look_up(query, of_plugins=plugin_language_servers(), **options)


def optional_code_lookup(workspace: Path) -> list[Tool]:
    """The tool that asks language servers, in a project that one is installed for."""
    try:
        files = LocalExecutionBackend(workspace, lambda: workspace).files_ending_in
        return [code_lookup_tool] if can_look_up(workspace, files, plugin_language_servers()) else []
    except (OSError, RuntimeError, ValueError):
        logger.warning("no language server is looked for", exc_info=True)
        return []


def _local_backend(workspace: Path, cwd: Callable[[], Path], **options: Any) -> LocalExecutionBackend:
    # In a copy that is thrown away commands reach nothing outside it, servers on this computer included, and no
    # language server is started for it: few run at a time, and they would outlive the copy.
    apart = Path(workspace).is_relative_to(copies_dir().resolve())
    return LocalExecutionBackend(workspace, cwd, **{
        "egress_setting": sandbox_egress, "network_policy": (lambda: "deny") if apart else sandbox_network_policy,
        "local_servers": (lambda: False) if apart else sandbox_local_servers, "cache_limit_gb": sandbox_cache_limit,
        "edit_checker": None if apart else _check_edit, "code_lookup": None if apart else _look_up_code, **options,
    })


def bind_local_runtime(permissions: PermissionService) -> PermissionService:
    permissions.execution_factory = permissions.execution_factory or AuthorizedExecution
    permissions.network_factory = permissions.network_factory or AuthorizedNetwork
    permissions.publisher = permissions.publisher or GitPublisher()
    permissions.sandbox_network_policy = sandbox_network_policy
    permissions.sandbox_package_registries = sandbox_package_registries
    permissions.sandbox_egress_mode = lambda: egress_mode(sandbox_egress())
    # On Linux every command has a localhost of its own.
    permissions.sandbox_local_servers = lambda: sys.platform == "darwin" and sandbox_local_servers()
    if not isinstance(permissions.temporary_roots, TemporaryRoots):
        permissions.temporary_roots = TemporaryRoots()
    permissions.backend_factory = permissions.backend_factory or _local_backend
    return permissions


def local_permission_service(project_root: Path) -> PermissionService:
    return bind_local_runtime(PermissionService(FilePermissionRepository(project_root)))


def assemble_tool_capabilities(
    session: Session | None,
    services,
    runtime_resources,
    *,
    workspace_dir: Path | None = None,
    permissions: PermissionService | None = None,
    **options,
) -> CapabilityAssembly:
    """Assemble with the authoritative local stores unless a service is given."""
    if permissions is None:
        root = getattr(session, "project_root", None) or workspace_dir or getattr(session, "workspace_dir", None) or Path.cwd()
        permissions = local_permission_service(Path(root).resolve())
    return _capabilities.assemble_tool_capabilities(
        session, services, runtime_resources, workspace_dir=workspace_dir,
        permissions=bind_local_runtime(permissions), **options,
    )
