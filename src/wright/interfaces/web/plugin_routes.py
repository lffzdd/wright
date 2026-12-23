"""HTTP adapter for plugins. They belong to the user, so there are no routes per project."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ...application.composition.plugins import PluginService
from ...domain.model.plugin import PluginError
from .errors import error_detail

BASE = "/settings/plugins"


class PluginInstallRequest(BaseModel):
    source: str = Field(min_length=1, max_length=2_000)
    name: str = Field(default="", max_length=200)
    # The programs outside the sandbox that the person saw and agreed to.
    agreed: list[str] = Field(default_factory=list, max_length=500)


class PluginUpdateRequest(BaseModel):
    agreed: list[str] = Field(default_factory=list, max_length=500)


class PluginSwitchRequest(BaseModel):
    enabled: bool


def _refused(exc: PluginError) -> HTTPException:
    return HTTPException(status_code=400, detail=error_detail(exc))


def add_plugin_routes(router: APIRouter, auth: Any) -> None:
    service = PluginService()

    @router.get(BASE)
    def read_plugins(_: None = auth) -> dict[str, Any]:
        return {"plugins": service.rows()}

    @router.post(BASE)
    def install_plugin(body: PluginInstallRequest, _: None = auth) -> dict[str, Any]:
        try:
            return service.install(body.source, body.name, body.agreed)
        except PluginError as exc:
            raise _refused(exc) from exc

    @router.post(f"{BASE}/{{name}}/update")
    def update_plugin(name: str, body: PluginUpdateRequest, _: None = auth) -> dict[str, Any]:
        try:
            return service.update(name, body.agreed)
        except PluginError as exc:
            raise _refused(exc) from exc

    @router.put(f"{BASE}/{{name}}")
    def switch_plugin(name: str, body: PluginSwitchRequest, _: None = auth) -> dict[str, Any]:
        try:
            service.set_enabled(name, body.enabled)
        except PluginError as exc:
            raise _refused(exc) from exc
        return {"plugins": service.rows()}

    @router.delete(f"{BASE}/{{name}}")
    def remove_plugin(name: str, _: None = auth) -> dict[str, Any]:
        try:
            service.remove(name)
        except PluginError as exc:
            raise _refused(exc) from exc
        return {"plugins": service.rows()}


__all__ = ["add_plugin_routes"]
