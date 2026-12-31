"""Resolve and edit typed settings for one project."""

from __future__ import annotations

import platform
from pathlib import Path
from typing import Any

from ... import __version__
from ...core.logger import get_logger
from ...core.paths import user_instructions_path
from ...domain.gateway.file_opener import IFileOpener
from ...domain.gateway.settings import SettingsStore
from ...domain.model.chatgpt import disconnected
from ...domain.model.settings import (
    SETTING_SPECS,
    SPECS_BY_KEY,
    SettingScope,
    SettingsError,
    WrightSettings,
)
from ...domain.policy.settings import (
    ResolvedSettings,
    environment_layer,
    flatten,
    resolve_settings,
    validate_write,
)
from ..models.chatgpt import ChatGPTService
from ..models.directory import ModelDirectory

logger = get_logger(__name__)

# Process switches that stay environment-only: they locate the files settings
# live in, or are test hooks. Shown read-only; none of them holds a secret.
ENVIRONMENT_ONLY: tuple[tuple[str, str], ...] = (
    ("WRIGHT_HOME", "Where Wright keeps its state, settings and keys; default ~/.wright."),
    ("WRIGHT_MEMORY_DIR", "Where long-term memory is stored."),
    ("WRIGHT_PERMISSION_CONFIG", "Permission file used instead of ~/.wright/permission_settings.json."),
    ("WRIGHT_PERMISSION_INTERACTIVE", "1 forces approval prompts; any other value turns them off."),
)
_INTERNAL_ENV_ONLY = frozenset({"WRIGHT_PERMISSION_INTERACTIVE"})


class SettingsService:
    def __init__(
        self,
        store: SettingsStore,
        *,
        models: ModelDirectory | None = None,
        chatgpt: ChatGPTService | None = None,
        file_opener: IFileOpener | None = None,
    ) -> None:
        self.store = store
        self.models = models
        self.chatgpt = chatgpt
        self.file_opener = file_opener

    def resolve(self) -> ResolvedSettings:
        """Merge every layer. Raises SettingsError when a trusted layer is unusable.

        An unreadable user file is an error, because ignoring it could drop
        an endpoint the person set. An unreadable project file is only a
        warning: it can set nothing that matters for safety.
        """
        user = self.store.read("user")
        warnings: list[str] = []
        try:
            project = self.store.read("project")
        except SettingsError as exc:
            warnings.append(f"Ignored project settings: {exc}")
            project = {}
        resolved = resolve_settings(
            user=user,
            project=project,
            environ=self.store.environment(),
            user_label=str(self.store.path("user")),
            project_label=str(self.store.path("project") or "project settings"),
        )
        if warnings:
            resolved = ResolvedSettings(resolved.settings, (*warnings, *resolved.warnings))
        return resolved

    def load(self) -> WrightSettings:
        """Resolve and log any ignored keys."""
        resolved = self.resolve()
        for warning in resolved.warnings:
            logger.warning("%s", warning)
        return resolved.settings

    def describe(self) -> dict[str, Any]:
        """Every key with its effective value and layer, for a settings editor."""
        resolved = self.resolve()
        settings = resolved.settings
        environ = self.store.environment()
        env_keys = environment_layer(environ)
        user = flatten(self.store.read("user"))
        try:
            project = flatten(self.store.read("project"))
        except SettingsError:
            project = {}
        project_path = self.store.path("project")
        items = []
        for spec in SETTING_SPECS:
            items.append({
                "key": spec.key,
                "kind": spec.kind,
                "choices": list(spec.choices),
                "minimum": spec.minimum,
                "description": spec.description,
                "default": spec.to_json(spec.default),
                "value": spec.to_json(settings.value(spec.key)),
                "source": settings.sources.get(spec.key, "default"),
                "user_value": user.get(spec.key),
                "project_value": project.get(spec.key),
                "env": list(spec.env),
                "env_override": spec.key in env_keys,
                # The variable that decides it, when one does.
                "env_set": next((name for name in spec.env if (environ.get(name) or "").strip()), None)
                if spec.key in env_keys else None,
                "scopes": ["user", "project"] if spec.project_safe else ["user"],
            })
        if self.models is not None:
            # Lists that are missing or old show up on the next look.
            self.models.refresh_stale_in_background(settings.llm)
        return {
            "app": {"version": __version__, "platform": _platform_label()},
            "paths": {
                "user": str(self.store.path("user")),
                "instructions": str(user_instructions_path()),
                "project": str(project_path) if project_path is not None else None,
                # For showing paths shortly: ~ for the home folder, ./ inside the project.
                "home": str(Path.home()),
                "project_root": str(project_path.parent.parent) if project_path is not None else None,
            },
            "settings": items,
            "warnings": list(resolved.warnings),
            "models": (
                self.models.overview(settings.llm, self.store.environment())
                if self.models is not None else None
            ),
            "chatgpt": self.chatgpt.status() if self.chatgpt is not None else disconnected().as_dict(),
            "editors": (
                self.file_opener.detect_editors(settings.ui.file_editor).as_dict()
                if self.file_opener is not None else None
            ),
            "environment": [
                {"name": name, "value": environ.get(name) or None, "description": text}
                for name, text in ENVIRONMENT_ONLY
                if name not in _INTERNAL_ENV_ONLY or bool((environ.get(name) or "").strip())
            ],
        }

    def stored(self, scope: SettingScope, key: str) -> Any:
        """What one file says about a key, whatever the other layers say; its default where the file says nothing usable."""
        spec = SPECS_BY_KEY[key]
        raw = flatten(self.store.read(scope)).get(key)
        try:
            return spec.default if raw is None else spec.coerce(raw)
        except SettingsError:
            return spec.default

    def update(self, scope: SettingScope, key: str, value: Any) -> None:
        """Write one key to the user or project file; ``None`` removes it."""
        if scope == "project" and self.store.path("project") is None:
            raise SettingsError("No project is open, so there is no project settings file")
        self.store.write(scope, key, validate_write(scope, key, value))


def _platform_label() -> str:
    names = {"Darwin": "macOS", "Windows": "Windows", "Linux": "Linux"}
    system = names.get(platform.system(), platform.system() or "Unknown")
    machine = platform.machine().strip()
    return f"{system} ({machine})" if machine else system


__all__ = ["SettingsService"]
