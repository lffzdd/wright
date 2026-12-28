"""HTTP adapter for reaching this computer from a phone: the relay, pairing, and the paired phones."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ...application.composition.remote import RemoteAccess, RemoteError
from ...domain.model.settings import SettingsError
from ..background.resident import ResidentError, start, supported
from ..qr import qr_rows
from .errors import error_detail

BASE = "/settings/remote"


class RemoteBody(BaseModel):
    enabled: bool | None = None
    relay: str | None = None
    password: str | None = None


def add_remote_routes(router: APIRouter, auth: Any) -> None:
    @router.get(BASE)
    def read_remote(_: None = auth) -> dict[str, Any]:
        return RemoteAccess().view()

    @router.put(BASE)
    def change_remote(body: RemoteBody, _: None = auth) -> dict[str, Any]:
        try:
            RemoteAccess().change(enabled=body.enabled, relay=body.relay, password=body.password)
            if body.enabled and supported():
                start()  # so that the phone still finds the computer when this window is closed
        except (RemoteError, SettingsError) as exc:
            raise HTTPException(status_code=422, detail=error_detail(exc)) from exc
        except (ResidentError, OSError) as exc:
            raise HTTPException(status_code=500, detail=error_detail(exc)) from exc
        return RemoteAccess().view()

    @router.post(f"{BASE}/invitation")
    def invite_phone(_: None = auth) -> dict[str, Any]:
        try:
            invitation = RemoteAccess().invite()
        except RemoteError as exc:
            raise HTTPException(status_code=409, detail=error_detail(exc)) from exc
        return {**invitation, "code": qr_rows(invitation["url"])}

    @router.delete(f"{BASE}/devices/{{device}}")
    def remove_phone(device: str, _: None = auth) -> dict[str, Any]:
        RemoteAccess().remove(device)
        return RemoteAccess().view()


__all__ = ["add_remote_routes"]
