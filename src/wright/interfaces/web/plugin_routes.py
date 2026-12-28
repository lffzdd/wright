"""HTTP adapter for plugins. They belong to the user, so there are no routes per project."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ...application.composition.plugins import PluginService
from ...domain.model.plugin import PluginError
from .errors import error_detail

BASE = "/settings/plugins"
MARKETS = "/settings/marketplaces"


class PluginInstallRequest(BaseModel):
    source: str = Field(min_length=1, max_length=2_000)
    name: str = Field(default="", max_length=200)
    # The programs outside the sandbox that the person saw and agreed to.
    agreed: list[str] = Field(default_factory=list, max_length=500)
    # Whether the page showed which parts do not work here.
    seen: bool = False


class PluginPreviewRequest(BaseModel):
    source: str = Field(min_length=1, max_length=2_000)
    name: str = Field(default="", max_length=200)


class MarketplaceRequest(BaseModel):
    source: str = Field(min_length=1, max_length=2_000)


class PluginPartsRequest(BaseModel):
    names: list[str] = Field(min_length=1, max_length=12)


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
            return service.install(body.source, body.name, body.agreed, body.seen)
        except PluginError as exc:
            raise _refused(exc) from exc

    @router.post(f"{BASE}/preview")
    def preview_plugin(body: PluginPreviewRequest, _: None = auth) -> dict[str, Any]:
        try:
            return {"plugin": service.preview(body.source, body.name)}
        except PluginError as exc:
            raise _refused(exc) from exc

    @router.get(MARKETS)
    def read_marketplaces(_: None = auth) -> dict[str, Any]:
        return {"marketplaces": service.marketplaces()}

    @router.post(MARKETS)
    def add_marketplace(body: MarketplaceRequest, _: None = auth) -> dict[str, Any]:
        try:
            service.add_marketplace(body.source)
        except PluginError as exc:
            raise _refused(exc) from exc
        return {"marketplaces": service.marketplaces()}

    @router.post(f"{MARKETS}/{{name}}/refresh")
    def refresh_marketplace(name: str, _: None = auth) -> dict[str, Any]:
        try:
            service.refresh_marketplace(name)
        except PluginError as exc:
            raise _refused(exc) from exc
        return {"marketplaces": service.marketplaces()}

    @router.post(f"{MARKETS}/{{name}}/parts")
    def look_into_plugins(name: str, body: PluginPartsRequest, _: None = auth) -> dict[str, Any]:
        try:
            return {"parts": service.look_into(name, body.names)}
        except PluginError as exc:
            raise _refused(exc) from exc

    @router.delete(f"{MARKETS}/{{name}}")
    def remove_marketplace(name: str, _: None = auth) -> dict[str, Any]:
        try:
            service.remove_marketplace(name)
        except PluginError as exc:
            raise _refused(exc) from exc
        return {"marketplaces": service.marketplaces()}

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
