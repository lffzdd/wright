"""Bind the settings service to the JSON store."""

from __future__ import annotations

import os
import threading
from collections.abc import Callable
from pathlib import Path

from ...core.logger import set_configured_terminal_level
from ...core.paths import skill_directories, user_skills_dir
from ...domain.model.llm.providers import ProviderRegistry
from ...domain.model.settings import SettingsError, WrightSettings
from ...infrastructure.chatgpt import LocalChatGPTAuth
from ...infrastructure.config.mcp_config_store import JsonMcpConfigStore
from ...infrastructure.config.permission_store import (
    FilePermissionRepository,
    default_settings_path,
)
from ...infrastructure.config.provider_store import JsonProviderConfigStore
from ...infrastructure.config.secret_store import DotenvSecretStore
from ...infrastructure.config.settings_store import JsonSettingsStore
from ...infrastructure.llm.model_listing import HttpModelLister
from ...infrastructure.persistence.model_list_cache import JsonModelListCache
from ...infrastructure.storage.skill_registry import SkillRegistry
from ..models import (
    ChatGPTService,
    ChatGPTSignIn,
    EnvironmentCredentials,
    ModelDirectory,
    ProviderConfigService,
)
from ..permission.defaults import PermissionDefaults
from ..settings import SettingsService
from ..settings.secrets import SecretsService
from ..skills.catalog import EnabledSkills
from ..workspace.mcp_config import McpConfigService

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
    )


def settings_service(project_root: Path | None) -> SettingsService:
    return SettingsService(JsonSettingsStore(project_root), models=model_directory(), chatgpt=chatgpt_service())


def secrets_service() -> SecretsService:
    return SecretsService(DotenvSecretStore(), model_keys=_model_keys)


def _model_keys() -> tuple[str, ...]:
    try:
        return provider_config_service().registry().key_envs()
    except ValueError:
        # An unreadable provider file still leaves the built-in keys editable.
        return ProviderRegistry().key_envs()


def permission_defaults(project_root: Path | None) -> PermissionDefaults:
    return PermissionDefaults(FilePermissionRepository(project_root), settings_path=str(default_settings_path()))


def mcp_config_service(project_root: Path | None) -> McpConfigService:
    """Project servers count as trusted only through the user-only mcp.trust_project."""
    trusted = settings_service(None).load().mcp.trust_project
    return McpConfigService(JsonMcpConfigStore(project_root), project_trusted=trusted)


def skill_switches(project_root: Path | None) -> EnabledSkills:
    """The skill catalog with its on/off switches, without a session."""
    directories = skill_directories(project_root) if project_root is not None else [user_skills_dir()]
    return EnabledSkills(SkillRegistry(directories), disabled_skills(project_root), write_disabled_skills(project_root))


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


def disabled_skills(project_root: Path | None, initial: tuple[str, ...] = ()) -> Callable[[], tuple[str, ...]]:
    """Read ``skills.disabled`` afresh on each call.

    A settings file that stops parsing keeps the last good value, so a typo
    does not quietly turn every skill back on.
    """
    last = [initial]

    def read() -> tuple[str, ...]:
        try:
            last[0] = settings_service(project_root).load().skills.disabled
        except SettingsError:
            pass
        return last[0]

    return read


def write_disabled_skills(project_root: Path | None) -> Callable[[tuple[str, ...]], None]:
    """Save ``skills.disabled`` to the project file, or the user file without a project."""

    def write(ids: tuple[str, ...]) -> None:
        service = settings_service(project_root)
        if service.load().sources.get("skills.disabled") == "env":
            raise SettingsError("skills.disabled is set by WRIGHT_DISABLED_SKILLS; change it there")
        service.update("project" if project_root is not None else "user", "skills.disabled", list(ids))

    return write


__all__ = [
    "chatgpt_service",
    "disabled_skills",
    "load_settings",
    "mcp_config_service",
    "model_directory",
    "permission_defaults",
    "provider_config_service",
    "sandbox_egress",
    "secrets_service",
    "settings_service",
    "skill_switches",
    "write_disabled_skills",
]
