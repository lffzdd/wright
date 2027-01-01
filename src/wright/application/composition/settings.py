"""Bind the settings service to the JSON store."""

from __future__ import annotations

import asyncio
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

from ...core.logger import get_logger, set_configured_terminal_level
from ...core.paths import (
    builtin_skills_dir,
    memory_dir,
    project_id,
    project_permission_settings_path,
    skill_directories,
    user_instructions_path,
    user_skills_dir,
    wright_home,
)
from ...core.temp_files import prune_session_temps, session_temp, shared_temp
from ...domain.gateway.tool_capabilities import CommandLimits
from ...domain.model.llm.providers import ProviderConfigError, ProviderRegistry
from ...domain.model.memory import GLOBAL_SPACE_ID, repo_space_id
from ...domain.model.settings import (
    SettingsError,
    ToolsSettings,
    WrightSettings,
)
from ...domain.model.skills import SkillMeta
from ...infrastructure.chatgpt import LocalChatGPTAuth
from ...infrastructure.config.bundle import ConfigBundle
from ...infrastructure.config.mcp_config_store import JsonMcpConfigStore
from ...infrastructure.config.mcp_trust import JsonMcpTrust
from ...infrastructure.config.permission_store import (
    FilePermissionRepository,
    default_settings_path,
)
from ...infrastructure.config.provider_store import JsonProviderConfigStore
from ...infrastructure.config.secret_store import DotenvSecretStore, UserSecretStore
from ...infrastructure.config.settings_store import JsonSettingsStore
from ...infrastructure.llm.model_listing import HttpModelLister
from ...infrastructure.llm.models_dev import ModelsDevFetcher
from ...infrastructure.llm.usage_ledger import UsageLedger
from ...infrastructure.persistence.memory import DATABASE_NAME, SqliteMemoryStore
from ...infrastructure.persistence.model_list_cache import JsonModelListCache
from ...infrastructure.persistence.model_metadata_cache import JsonModelMetadataCache
from ...infrastructure.runtime import LocalExecutionBackend
from ...infrastructure.runtime.file_opener import SystemFileOpener
from ...infrastructure.runtime.fonts import installed_font_families
from ...infrastructure.storage.plugins import PluginLibrary
from ...infrastructure.storage.shared_folders import SharedFolders
from ...infrastructure.storage.skill_registry import SkillRegistry
from ...infrastructure.tools.mcp_client import McpManager, load_mcp_config
from ..memory.service import MemoryService
from ..models import (
    ChatGPTService,
    ChatGPTSignIn,
    EnvironmentCredentials,
    ModelDirectory,
    ProviderConfigService,
)
from ..permission.defaults import PermissionDefaults
from ..settings import SettingsService
from ..settings.config_files import ConfigFiles
from ..settings.secrets import SecretsService
from ..skills.catalog import EnabledSkills, SkillsOff
from ..workspace.files import PathRejected, resolve_inside
from ..workspace.mcp_config import McpConfigService
from .knowledge import KnowledgeLibrary
from .lifecycle_loader import hooks_path
from .project_hooks import ProjectHooks

logger = get_logger(__name__)
_chatgpt_lock = threading.Lock()
_chatgpt: ChatGPTService | None = None


def chatgpt_service() -> ChatGPTService:
    """Process-wide Sign in with ChatGPT adapter; profiles follow WRIGHT_HOME."""
    global _chatgpt
    with _chatgpt_lock:
        if _chatgpt is None:
            _chatgpt = ChatGPTService(LocalChatGPTAuth())
        return _chatgpt


def provider_config_service() -> ProviderConfigService:
    return ProviderConfigService(JsonProviderConfigStore(), JsonModelListCache())


def model_directory() -> ModelDirectory:
    """Providers from ~/.wright/providers.json, keys from the live environment."""
    return ModelDirectory(
        provider_config_service(),
        EnvironmentCredentials(os.environ, [ChatGPTSignIn(chatgpt_service())]),
        JsonModelListCache(),
        HttpModelLister(),
        metadata_cache=JsonModelMetadataCache(),
        metadata_fetcher=ModelsDevFetcher(),
    )


def settings_service(project_root: Path | None) -> SettingsService:
    return SettingsService(
        JsonSettingsStore(project_root),
        models=model_directory(),
        chatgpt=chatgpt_service(),
        file_opener=SystemFileOpener(),
    )


def installed_fonts() -> list[str]:
    return installed_font_families()


def secrets_service() -> SecretsService:
    return SecretsService(UserSecretStore(prefer_keychain=_keys_go_to_keychain), model_keys=_model_keys)


def _keys_go_to_keychain() -> bool:
    try:
        return settings_service(None).load().keys.storage != "file"
    except SettingsError:
        return True


def project_hooks(project_root: Path) -> ProjectHooks:
    """The hooks a project brings along, with the user's answer to them."""
    hooks = settings_service(None).load().hooks
    return ProjectHooks(project_root, project_root, trust_all=hooks.trust_project, chosen=hooks_path(hooks.config))


def _model_keys() -> tuple[str, ...]:
    try:
        return provider_config_service().registry().key_envs()
    except ValueError:
        # An unreadable provider file still leaves the built-in keys editable.
        return ProviderRegistry().key_envs()


def permission_defaults(project_root: Path | None) -> PermissionDefaults:
    root = project_root or Path.home()
    project_path = str(project_permission_settings_path(project_root)) if project_root is not None else None
    return PermissionDefaults(
        FilePermissionRepository(project_root),
        settings_path=str(default_settings_path()),
        project_settings_path=project_path,
        project_root=project_root,
        backend=LocalExecutionBackend(root, lambda: root),
    )


def config_files(project_root: Path | None) -> ConfigFiles:
    """The files the Settings page lists, from the same stores that read them."""
    settings = settings_service(project_root).store
    mcp = JsonMcpConfigStore(project_root)
    return ConfigFiles({
        "settings": settings.path("user"),
        "instructions": user_instructions_path(),
        "project_settings": settings.path("project"),
        "permissions": default_settings_path(),
        "project_permissions": project_permission_settings_path(project_root) if project_root is not None else None,
        "keys": DotenvSecretStore().path(),
        "mcp": mcp.path("user"),
        "project_mcp": mcp.path("project"),
    }, SystemFileOpener())


def open_in_editor(
    root: Path, relative: str, line: int | None = None, *, editor: str | None = None,
) -> str | None:
    """Open a file under ``root`` in ``editor``, or the code editor that ``ui.file_editor`` names."""
    path = resolve_inside(root, relative)
    if not path.is_file():
        raise PathRejected("path is not a file")
    chosen = editor or settings_service(None).load().ui.file_editor
    return SystemFileOpener().open_at(path, folder=root.resolve(), line=line, editor=chosen)


def mcp_config_service(project_root: Path | None) -> McpConfigService:
    """A project's servers need the user's approval: one by one, or all with the user-only mcp.trust_project."""
    return McpConfigService(
        JsonMcpConfigStore(project_root),
        project_trusted=settings_service(None).load().mcp.trust_project,
        trust=JsonMcpTrust(project_root) if project_root is not None else None,
        secrets=UserSecretStore(prefer_keychain=_keys_go_to_keychain),
    )


def check_mcp_connection(project_root: Path | None, scope: str, name: str, *, authenticate: bool) -> dict:
    service = mcp_config_service(project_root)
    path = service.store.path(scope)
    if path is None:
        raise ValueError("No project is open")
    if scope == "project":
        entry = service.store.servers(scope).get(name)
        if entry is not None and service.approval(name, entry) != "approved":
            raise ValueError(f"Approve the project's MCP server {name} first")
        path = service.store.file_of(scope, name) or path
    known = load_mcp_config(path, include_disabled=True, include_invalid=True)
    config = next((value for value in known if value.name == name), None)
    if config is None:
        raise ValueError("This MCP service is missing or invalid")
    manager = McpManager([config])
    # The same patience a session has; a first start may download the server.
    timeout = 125 if authenticate else config.startup_timeout or manager.startup_timeout
    try:
        return asyncio.run(asyncio.wait_for(manager.check_connection(config, authenticate=authenticate),
                                           timeout=timeout))
    except (asyncio.TimeoutError, TimeoutError):
        return {
            "status": "failed",
            "tool_count": 0,
            "log": ["failed"],
            "error": f"no answer within {timeout:g}s",
            "reason": "timeout",
        }
    finally:
        manager.shutdown()


def skill_switches(project_root: Path | None) -> EnabledSkills:
    """The skill catalog with its on/off switches, without a session."""
    directories = skill_directories(project_root) if project_root is not None else [user_skills_dir(), builtin_skills_dir()]
    shared = SharedFolders(project_root) if project_root is not None else None
    return EnabledSkills(
        SkillRegistry(directories, PluginLibrary(), shared), disabled_skills(project_root), write_disabled_skills(project_root),
        of_project=skill_of_project(project_root),
    )


def command_limits(tools: ToolsSettings) -> CommandLimits:
    if tools.shell_output == "default":
        return CommandLimits(hard_timeout=tools.shell_timeout)
    return CommandLimits(shown_bytes=int(tools.shell_output), hard_timeout=tools.shell_timeout)


def load_settings(project_root: Path | None) -> WrightSettings:
    """Effective settings for a project. Raises SettingsError on an unusable user file."""
    settings = settings_service(project_root).load()
    # The logger exists before settings do and reads the environment per
    # record; it only needs the level when it came from the settings file.
    source = settings.sources.get("logging.level")
    set_configured_terminal_level(settings.logging.level if source == "user" else None)
    return settings


def sandbox_egress() -> str:
    """``sandbox.egress`` from the user layer, read when a command starts.

    An unreadable settings file gives ``proxy``, the stricter mode.
    """
    try:
        return settings_service(None).load().sandbox.egress
    except SettingsError:
        return "proxy"


def configuration_bundle(project_root: Path | None) -> ConfigBundle:
    return ConfigBundle(project_root)


def usage_ledger() -> UsageLedger:
    return UsageLedger(wright_home() / "model-usage.sqlite3")


def knowledge_library(project_root: Path | None) -> KnowledgeLibrary:
    settings = settings_service(project_root).load()
    try:
        router = model_directory().router(settings.llm)
    except ProviderConfigError:
        router = None
    return KnowledgeLibrary(settings.knowledge, project_root, router)


def memory_summary(project_root: Path | None) -> dict:
    """Read-only counts of stored memories without creating an empty database."""
    root = memory_dir().expanduser().resolve()
    bound = project_id(project_root) if project_root is not None else ""
    scope = "project" if bound else "global"
    if not (root / DATABASE_NAME).is_file():
        return {"facts": 0, "episodes": 0, "storage_dir": str(root), "scope": scope}
    store = SqliteMemoryStore(root)
    try:
        service = MemoryService(store)
        all_spaces = service.list_spaces()
        known_ids = {space.id for space in all_spaces}
        space_ids = [GLOBAL_SPACE_ID, *(space.id for space in all_spaces if space.type == "personal")]
        if bound:
            repo_id = repo_space_id(bound)
            if repo_id in known_ids:
                space_ids.append(repo_id)
        facts = service.list_facts(space_ids=space_ids, statuses=("active", "quarantined"))
        episodes = service.list_episodes(space_ids=space_ids if bound else None)
        return {
            "facts": len(facts),
            "episodes": len(episodes),
            "storage_dir": str(root),
            "scope": scope,
        }
    finally:
        store.close()


def monthly_model_budget() -> int:
    return settings_service(None).load().llm.monthly_budget


def sandbox_network_policy() -> str:
    try:
        return settings_service(None).load().sandbox.network_policy
    except (SettingsError, OSError):
        return "deny"


def sandbox_package_registries() -> bool:
    try:
        return settings_service(None).load().sandbox.package_registries
    except (SettingsError, OSError):
        return False


def sandbox_local_servers() -> bool:
    """``sandbox.local_servers`` from the user layer; off when the file cannot be read.

    ``sandbox.network_policy`` is about other computers and has no say here: tests that
    start a server have to run without a network too.
    """
    try:
        return settings_service(None).load().sandbox.local_servers
    except (SettingsError, OSError):
        return False


def sandbox_cache_limit() -> int:
    """``sandbox.cache_limit_gb`` from the user layer; nothing is removed for size when the file cannot be read."""
    try:
        return settings_service(None).load().sandbox.cache_limit_gb
    except (SettingsError, OSError):
        return 0


def check_edits() -> bool:
    """``tools.check_edits`` from the user layer; off when the file cannot be read."""
    try:
        return settings_service(None).load().tools.check_edits
    except (SettingsError, OSError):
        return False


def sandbox_shared_tmp() -> bool:
    """``sandbox.shared_tmp`` from the user layer; off when the file cannot be read."""
    try:
        return settings_service(None).load().sandbox.shared_tmp
    except (SettingsError, OSError):
        return False


class TemporaryRoots:
    """The folders for temporary files: the session's own, then ``/tmp`` when it is open."""

    _SETTING_SECONDS = 1.0

    def __init__(self) -> None:
        self._shared = (float("-inf"), False)
        self._pruned = False

    def __call__(self, session_id: str, apart: tuple[Path, ...]) -> tuple[Path, ...]:
        """``apart`` are paths without links."""
        try:
            own = session_temp(session_id)
        except OSError:
            logger.exception("no temporary folder for session %s", session_id)
            return ()
        if not self._pruned:
            self._pruned = True
            threading.Thread(target=prune_session_temps, kwargs={"keep": session_id}, daemon=True).start()
        shared = shared_temp() if self._shared_allowed() else None
        # A project in /tmp keeps its neighbours out of reach, and nothing Wright
        # itself relies on may sit in a folder that commands can change.
        if shared is None or any(path.is_relative_to(shared) for path in (own.resolve(), *apart)):
            return (own,)
        return own, shared

    def _shared_allowed(self) -> bool:
        # Permissions are read many times a second while a command runs.
        read_at, allowed = self._shared
        now = time.monotonic()
        if now - read_at >= self._SETTING_SECONDS:
            allowed = sandbox_shared_tmp()
            self._shared = (now, allowed)
        return allowed


_SKILLS_OFF = "skills.disabled"


def disabled_skills(project_root: Path | None, initial: tuple[str, ...] = ()) -> Callable[[], SkillsOff]:
    """Read ``skills.disabled`` afresh on each call: the user's list, and what the project's adds to it.

    A settings file that stops parsing keeps the last good value, so a typo
    does not quietly turn every skill back on.
    """
    last = [SkillsOff(initial)]

    def read() -> SkillsOff:
        try:
            service = settings_service(project_root)
            settings = service.load()
            if settings.sources.get(_SKILLS_OFF) == "env":
                last[0] = SkillsOff(settings.skills.disabled)
            else:
                last[0] = SkillsOff(service.stored("user", _SKILLS_OFF),
                                    service.stored("project", _SKILLS_OFF) if project_root is not None else ())
        except SettingsError:
            pass
        return last[0]

    return read


def write_disabled_skills(project_root: Path | None) -> Callable[[SkillsOff, SkillsOff], None]:
    """Save ``skills.disabled`` to the files whose list changed; without a project there is only the user's."""

    def write(before: SkillsOff, after: SkillsOff) -> None:
        service = settings_service(project_root)
        if service.load().sources.get(_SKILLS_OFF) == "env":
            raise SettingsError("skills.disabled is set by WRIGHT_DISABLED_SKILLS; change it there")
        if project_root is None:
            service.update("user", _SKILLS_OFF, sorted(after.ids()) or None)
            return
        if after.everywhere != before.everywhere:
            service.update("user", _SKILLS_OFF, list(after.everywhere) or None)
        if after.project != before.project:
            service.update("project", _SKILLS_OFF, list(after.project) or None)

    return write


def skill_of_project(project_root: Path | None) -> Callable[[SkillMeta], bool]:
    """Whether a skill is in a folder of this project, so that no other one has it."""
    root = project_root.expanduser().resolve() if project_root is not None else None
    elsewhere = (user_skills_dir().resolve(), builtin_skills_dir().resolve())

    def owned(meta: SkillMeta) -> bool:
        if root is None or ":" in meta.id:
            return False
        path = meta.path.resolve()
        return path.is_relative_to(root) and not any(path.is_relative_to(folder) for folder in elsewhere)

    return owned


__all__ = [
    "TemporaryRoots",
    "chatgpt_service",
    "command_limits",
    "disabled_skills",
    "knowledge_library",
    "load_settings",
    "mcp_config_service",
    "memory_summary",
    "model_directory",
    "permission_defaults",
    "provider_config_service",
    "sandbox_cache_limit",
    "sandbox_egress",
    "sandbox_local_servers",
    "sandbox_package_registries",
    "sandbox_shared_tmp",
    "secrets_service",
    "settings_service",
    "skill_of_project",
    "skill_switches",
    "write_disabled_skills",
]
