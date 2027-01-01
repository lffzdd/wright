"""HTTP adapter for the Settings page (see docs/architecture/settings.md).

Every project-aware route exists twice: under ``/api/v1`` for the user layer
only, and under ``/api/v1/workspaces/{id}`` with that project's files too.
API keys and hooks belong to the user alone, so they have only the first.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ...application.composition.lifecycle_loader import (
    describe_hooks,
    hook_runs,
    open_hooks_file,
)
from ...application.composition.project_hooks import ProjectHooks
from ...application.composition.settings import (
    chatgpt_service,
    check_mcp_connection,
    config_files,
    configuration_bundle,
    installed_fonts,
    load_settings,
    mcp_config_service,
    memory_summary,
    model_directory,
    permission_defaults,
    project_hooks,
    provider_config_service,
    secrets_service,
    settings_service,
    skill_switches,
    usage_ledger,
)
from ...application.composition.stores import project_worktrees, worktree_setup
from ...application.composition.updates import newer_version, updates
from ...application.permission.defaults import PermissionDefaultsError
from ...application.settings.config_files import ConfigFileError, UnknownConfigFile
from ...application.settings.releases import ReleaseCheckError
from ...application.settings.updates import UpdateError
from ...application.workspace.mcp_config import McpConfigError
from ...domain.gateway.chatgpt import ChatGPTAuthError
from ...domain.gateway.installer import InstallError
from ...domain.model.chatgpt import CALLBACK_PATH
from ...domain.model.llm.providers import ProviderConfigError
from ...domain.model.settings import SettingsError
from ...domain.model.skills import SkillNotFoundError
from ..skill_text import localized_skills
from .background_routes import add_background_routes
from .block_routes import add_block_routes
from .browser_routes import add_browser_routes
from .errors import error_detail
from .import_routes import add_import_routes
from .knowledge_routes import add_knowledge_routes
from .mcp_registry_routes import add_mcp_registry_routes
from .plugin_routes import add_plugin_routes
from .remote_routes import add_remote_routes
from .work_routes import add_work_routes

Scope = Literal["user", "project"]


class SettingUpdateRequest(BaseModel):
    scope: Scope
    key: str
    # null removes the key from that file.
    value: Any = None


class SecretRequest(BaseModel):
    # null or empty removes the key.
    value: str | None = None


class SecretMoveRequest(BaseModel):
    to: Literal["keychain", "file"]


class ModeRequest(BaseModel):
    mode: str


class ToggleRequest(BaseModel):
    enabled: bool


class RuleRequest(BaseModel):
    effect: Literal["deny", "ask"]
    scope: Scope
    text: str


class BundleRequest(BaseModel):
    categories: list[str]
    operation: Literal["export", "import", "reset"]
    document: dict[str, Any] | None = None
    revision: str | None = None


class AllowRequest(BaseModel):
    scope: Scope
    resource: dict[str, Any]
    confirm: Literal[True]


class SkillRequest(BaseModel):
    enabled: bool
    # Off in this project only; otherwise in every one.
    here: bool = False


class McpTrustRequest(BaseModel):
    approved: bool


class WorktreeSetupRequest(BaseModel):
    commands: list[str]
    patterns: list[str]


class McpServerRequest(BaseModel):
    scope: Scope
    transport: Literal["stdio", "http", "sse"]
    command: str | None = None
    args: list[str] | None = None
    url: str | None = None
    # A null value keeps the stored one, so the page never needs to see it.
    env: dict[str, str | None] | None = None
    headers: dict[str, str | None] | None = None
    enabled: bool | None = None
    # The server's name before a rename.
    previous: str | None = None
    # Names among env and headers whose values go to where API keys are kept.
    secret: list[str] = Field(default_factory=list, max_length=50)


class McpEnabledRequest(BaseModel):
    enabled: bool


def describe_settings(project_root: Path | None) -> dict[str, Any]:
    try:
        return settings_service(project_root).describe()
    except SettingsError as exc:
        # An unreadable user file: say so instead of showing defaults.
        raise _refused(exc, 409) from exc


def update_setting(project_root: Path | None, body: SettingUpdateRequest) -> dict[str, Any]:
    service = settings_service(project_root)
    try:
        service.update(body.scope, body.key, body.value)
    except SettingsError as exc:
        raise _refused(exc) from exc
    return describe_settings(project_root)


class ProviderBody(BaseModel):
    template: str | None = None
    id: str | None = None
    name: str | None = None
    base_url: str | None = None
    protocol: Literal["auto", "chat", "responses", "messages"] | None = None
    needs_key: bool | None = None


class ProviderChange(BaseModel):
    name: str | None = None
    base_url: str | None = None
    protocol: Literal["auto", "chat", "responses", "messages"] | None = None
    enabled: bool | None = None
    # {"model": "chat" | "responses" | "messages"}; empty removes them.
    model_protocols: dict[str, str] | None = None
    manual_models: list[str] | None = None


def _refused(exc: Exception, status: int = 400) -> HTTPException:
    return HTTPException(status_code=status, detail=error_detail(exc))


def _replaced(change: Callable[[], str]) -> dict[str, str]:
    """The version that was installed; empty when it ran already."""
    try:
        return {"version": change()}
    except ReleaseCheckError as exc:
        raise _refused(exc, 502) from exc
    except (UpdateError, InstallError, OSError) as exc:
        raise _refused(exc) from exc


def add_settings_routes(
    router: APIRouter,
    require: Callable[[Request], None],
    resolve_root: Callable[[str], Path],
    hooks_option: Path | None = None,
    session_hooks: Callable[[], list[tuple[Any, ...]]] = list,
) -> None:
    """``hooks_option`` is ``--hooks-config``; ``session_hooks`` gives what each open session loaded."""

    def no_project() -> Path | None:
        return None

    def workspace(registered_id: str) -> Path | None:
        return resolve_root(registered_id)

    for prefix, root_of in (("", no_project), ("/workspaces/{registered_id}", workspace)):
        _add_project_routes(router, prefix, Depends(require), Depends(root_of))
    _add_user_routes(router, Depends(require))
    _add_hook_routes(router, Depends(require), hooks_option, session_hooks)
    add_plugin_routes(router, Depends(require))
    add_work_routes(router, Depends(require), resolve_root)
    add_mcp_registry_routes(router, Depends(require))
    add_browser_routes(router, Depends(require))
    add_background_routes(router, Depends(require))
    add_remote_routes(router, Depends(require))


def _add_project_routes(router: APIRouter, prefix: str, auth: Any, root_dependency: Any) -> None:
    base = f"{prefix}/settings"

    @router.get(base)
    def read_settings(_: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        return describe_settings(root)

    @router.put(base)
    def write_setting(body: SettingUpdateRequest, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        return update_setting(root, body)

    # Wright's configuration files, named by key: read-only contents, or open in the desktop editor.
    @router.get(f"{base}/files/{{key}}")
    def read_config_file(key: str, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        try:
            return config_files(root).read(key)
        except ConfigFileError as exc:
            raise _refused(exc, 404 if isinstance(exc, UnknownConfigFile) else 400) from exc

    @router.post(f"{base}/files/{{key}}/open")
    def open_config_file(key: str, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        try:
            return config_files(root).open(key)
        except ConfigFileError as exc:
            raise _refused(exc, 404 if isinstance(exc, UnknownConfigFile) else 400) from exc

    @router.post(f"{base}/configuration")
    def configuration(
        body: BundleRequest, _: None = auth, root: Path | None = root_dependency,
    ) -> dict[str, Any]:
        try:
            bundle = configuration_bundle(root)
            if body.operation == "export":
                return bundle.export(body.categories)
            if body.operation == "import" and body.document is None:
                raise ValueError("Choose a configuration backup to import")
            return bundle.apply(body.categories, body.document if body.operation == "import" else None, body.revision)
        except (ValueError, TypeError, OSError) as exc:
            raise _refused(exc) from exc

    @router.get(f"{base}/hooks/project")
    def read_project_hooks(_: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        """The hooks that the repository brings along."""
        return _project_hooks(root).view()

    @router.put(f"{base}/hooks/project/trust")
    def trust_project_hooks(body: McpTrustRequest, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        hooks = _project_hooks(root)
        try:
            hooks.decide(body.approved)
        except (ValueError, OSError) as exc:
            raise _refused(exc) from exc
        return hooks.view()

    @router.get(f"{base}/worktrees")
    def read_worktree_setup(_: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        """What a new worktree of this project starts from and gets."""
        return _worktrees(root)

    @router.put(f"{base}/worktrees")
    def save_worktree_setup(body: WorktreeSetupRequest, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        try:
            _worktree_setup(root).save(body.commands, body.patterns)
        except (ValueError, OSError) as exc:
            raise _refused(exc) from exc
        return _worktrees(root)

    @router.put(f"{base}/worktrees/trust")
    def trust_worktree_setup(body: McpTrustRequest, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        try:
            _worktree_setup(root).decide(body.approved)
        except (ValueError, OSError) as exc:
            raise _refused(exc) from exc
        return _worktrees(root)

    @router.get(f"{base}/hooks/runs")
    def read_hook_runs(_: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        return hook_runs(root)

    @router.get(f"{base}/release")
    def release(_: None = auth) -> dict[str, Any]:
        try:
            return updates().check()
        except ReleaseCheckError as exc:
            raise _refused(exc, 502) from exc

    @router.get(f"{base}/release/newer")
    def newer_release(_: None = auth) -> dict[str, str]:
        return {"version": newer_version()}

    @router.post(f"{base}/release/install")
    def install_release(_: None = auth) -> dict[str, str]:
        return _replaced(updates().update)

    @router.post(f"{base}/release/back")
    def previous_release(_: None = auth) -> dict[str, str]:
        return _replaced(updates().back)

    @router.get(f"{base}/usage")
    def model_usage(_: None = auth) -> dict[str, Any]:
        return usage_ledger().month()

    add_knowledge_routes(router, base, auth, root_dependency)
    add_block_routes(router, base, auth, root_dependency)
    add_import_routes(router, base, auth, root_dependency)

    @router.get(f"{base}/memory/summary")
    def read_memory_summary(_: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        return memory_summary(root)

    @router.get(f"{base}/permissions")
    def read_permissions(_: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        try:
            return permission_defaults(root).describe()
        except PermissionDefaultsError as exc:
            raise _refused(exc, 409) from exc

    @router.put(f"{base}/permissions/mode")
    def write_mode(body: ModeRequest, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        try:
            return permission_defaults(root).set_mode(body.mode)
        except PermissionDefaultsError as exc:
            raise _refused(exc) from exc

    @router.put(f"{base}/permissions/read-only-commands")
    def write_read_only_commands(body: ToggleRequest, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        try:
            return permission_defaults(root).set_read_only_commands(body.enabled)
        except PermissionDefaultsError as exc:
            raise _refused(exc) from exc

    @router.post(f"{base}/permissions/rules")
    def add_rule(body: RuleRequest, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        try:
            return permission_defaults(root).add_rule(body.text, body.effect, body.scope)
        except PermissionDefaultsError as exc:
            raise _refused(exc) from exc

    @router.post(f"{base}/permissions/allow")
    def add_allow(body: AllowRequest, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        try:
            return permission_defaults(root).add_allow(body.resource, body.scope)
        except PermissionDefaultsError as exc:
            raise _refused(exc) from exc

    @router.delete(f"{base}/permissions/rules/{{scope}}/{{rule_id}}")
    def remove_rule(scope: Scope, rule_id: str, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        try:
            return permission_defaults(root).remove_rule(rule_id, scope)
        except PermissionDefaultsError as exc:
            raise _refused(exc) from exc

    @router.get(f"{base}/skills")
    def read_skills(_: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        return _skills_view(root)

    @router.put(f"{base}/skills/{{skill_id}}")
    def write_skill(skill_id: str, body: SkillRequest, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        try:
            skill_switches(root).set_enabled(skill_id, body.enabled, here=body.here)
        except SkillNotFoundError as exc:
            raise _refused(exc, 404) from exc
        except SettingsError as exc:
            raise _refused(exc) from exc
        return _skills_view(root)

    @router.get(f"{base}/mcp")
    def read_mcp(_: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        return _mcp(root).describe()

    @router.put(f"{base}/mcp/{{name}}")
    def write_mcp(name: str, body: McpServerRequest, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        form = body.model_dump(exclude={"scope", "previous", "secret"})
        try:
            return _mcp(root).save(body.scope, name, form, previous=body.previous, secret=body.secret)
        except McpConfigError as exc:
            raise _refused(exc) from exc

    @router.put(f"{base}/mcp/{{scope}}/{{name}}/enabled")
    def toggle_mcp(
        scope: Scope, name: str, body: McpEnabledRequest, _: None = auth, root: Path | None = root_dependency,
    ) -> dict[str, Any]:
        try:
            return _mcp(root).set_enabled(scope, name, body.enabled)
        except McpConfigError as exc:
            raise _refused(exc) from exc

    @router.put(f"{base}/mcp/{{name}}/trust")
    def trust_mcp(name: str, body: McpTrustRequest, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        try:
            return _mcp(root).decide(name, body.approved)
        except McpConfigError as exc:
            raise _refused(exc) from exc

    @router.post(f"{base}/mcp/{{scope}}/{{name}}/check")
    def check_mcp(
        scope: Scope, name: str, authenticate: bool = False, _: None = auth, root: Path | None = root_dependency,
    ) -> dict[str, Any]:
        try:
            return check_mcp_connection(root, scope, name, authenticate=authenticate)
        except (ValueError, OSError, TimeoutError) as exc:
            raise _refused(exc) from exc

    @router.delete(f"{base}/mcp/{{scope}}/{{name}}")
    def remove_mcp(scope: Scope, name: str, _: None = auth, root: Path | None = root_dependency) -> dict[str, Any]:
        try:
            return _mcp(root).remove(scope, name)
        except McpConfigError as exc:
            raise _refused(exc) from exc


def _add_hook_routes(
    router: APIRouter, auth: Any, option: Path | None, session_hooks: Callable[[], list[tuple[Any, ...]]],
) -> None:
    """Look at the hooks file, or open it in the editor. The page never writes one: a hook runs commands."""

    def setting() -> str:
        try:
            return load_settings(None).hooks.config
        except SettingsError as exc:
            raise _refused(exc, 409) from exc

    @router.get("/settings/hooks")
    def read_hooks(_: None = auth) -> dict[str, Any]:
        return describe_hooks(setting(), option, session_hooks())

    @router.post("/settings/hooks/open")
    def open_hooks(_: None = auth) -> dict[str, Any]:
        try:
            return open_hooks_file(setting(), option)
        except ConfigFileError as exc:
            raise _refused(exc, 404 if isinstance(exc, UnknownConfigFile) else 400) from exc


def _add_user_routes(router: APIRouter, auth: Any) -> None:
    @router.get("/settings/fonts")
    def read_fonts(_: None = auth) -> dict[str, Any]:
        return {"families": installed_fonts()}

    @router.get("/settings/secrets")
    def read_secrets(_: None = auth) -> dict[str, Any]:
        return secrets_service().describe()

    @router.put("/settings/secrets/{name}")
    def write_secret(name: str, body: SecretRequest, _: None = auth) -> dict[str, Any]:
        try:
            return secrets_service().set(name, body.value)
        except SettingsError as exc:
            raise _refused(exc) from exc

    @router.post("/settings/secrets/move")
    def move_secrets(body: SecretMoveRequest, _: None = auth) -> dict[str, Any]:
        return secrets_service().move(body.to)

    @router.delete("/settings/secrets/{name}")
    def remove_secret(name: str, _: None = auth) -> dict[str, Any]:
        try:
            return secrets_service().set(name, None)
        except SettingsError as exc:
            raise _refused(exc) from exc

    @router.post("/settings/chatgpt/login")
    def chatgpt_login(request: Request, _: None = auth) -> dict[str, Any]:
        host = request.url.hostname or ""
        if host not in {"127.0.0.1", "localhost", "testserver"}:
            raise HTTPException(status_code=400, detail="ChatGPT sign-in is only available on this machine")
        port = request.url.port or 80
        redirect_uri = f"http://127.0.0.1:{port}{CALLBACK_PATH}"
        try:
            url = chatgpt_service().start_login(redirect_uri)
        except ChatGPTAuthError as exc:
            raise _refused(exc) from exc
        # The page opens it: this process may run on a server without a browser.
        return {"ok": True, "url": url, **chatgpt_service().status()}

    @router.delete("/settings/chatgpt")
    def chatgpt_logout(_: None = auth) -> dict[str, Any]:
        return chatgpt_service().logout()

    # Providers are user-only: a provider decides where a key is sent.
    @router.post("/settings/providers")
    def add_provider(body: ProviderBody, _: None = auth) -> dict[str, Any]:
        try:
            return model_directory().add_provider(body.model_dump(exclude_none=True)).as_dict()
        except ProviderConfigError as exc:
            raise _refused(exc) from exc

    @router.put("/settings/providers/{provider_id}")
    def change_provider(provider_id: str, body: ProviderChange, _: None = auth) -> dict[str, Any]:
        try:
            return model_directory().update_provider(provider_id, body.model_dump(exclude_unset=True)).as_dict()
        except ProviderConfigError as exc:
            raise _refused(exc) from exc

    @router.delete("/settings/providers/{provider_id}")
    def remove_provider(provider_id: str, _: None = auth) -> dict[str, Any]:
        try:
            provider_config_service().remove(provider_id)
        except ProviderConfigError as exc:
            raise _refused(exc) from exc
        return {"ok": True}

    @router.post("/settings/providers/{provider_id}/models")
    def refresh_provider_models(provider_id: str, _: None = auth) -> dict[str, Any]:
        try:
            listed = model_directory().refresh(provider_id)
        except ProviderConfigError as exc:
            raise _refused(exc) from exc
        return {"count": len(listed.models), "fetched_at": listed.fetched_at, "error": listed.error or None}


def _skills_view(root: Path | None) -> dict[str, Any]:
    try:
        source = settings_service(root).load().sources.get("skills.disabled", "default")
    except SettingsError as exc:
        raise _refused(exc, 409) from exc
    catalog = skill_switches(root)
    return {"skills": localized_skills(catalog.rows()), "errors": list(catalog.scan_errors()), "locked": source == "env"}


def _project_hooks(root: Path | None) -> ProjectHooks:
    if root is None:
        raise HTTPException(status_code=404, detail="No project is open")
    return project_hooks(root)


def _worktree_setup(root: Path | None):
    if root is None:
        raise HTTPException(status_code=404, detail="No project is open")
    return worktree_setup(root)


def _worktrees(root: Path | None) -> dict[str, Any]:
    return {**_worktree_setup(root).view(), "branches": project_worktrees(root).branches()}


def _mcp(root: Path | None):
    try:
        return mcp_config_service(root)
    except SettingsError as exc:
        raise _refused(exc, 409) from exc


__all__ = ["SettingUpdateRequest", "add_settings_routes", "describe_settings", "update_setting"]
