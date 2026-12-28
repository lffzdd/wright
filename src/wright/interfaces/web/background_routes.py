"""HTTP adapter for the background console: whether it runs, and whether it starts at login."""

from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..background.resident import (
    ResidentError,
    resident,
    set_login_start,
    start,
    starts_at_login,
    stop_resident,
    supported,
)
from .errors import error_detail

BASE = "/settings/background"


class BackgroundBody(BaseModel):
    running: bool | None = None
    at_login: bool | None = None


def add_background_routes(router: APIRouter, auth: Any) -> None:
    @router.get(BASE)
    def read_background(_: None = auth) -> dict[str, Any]:
        return _view()

    @router.put(BASE)
    def change_background(body: BackgroundBody, _: None = auth) -> dict[str, Any]:
        try:
            if body.at_login is not None:
                set_login_start(body.at_login)
            if body.running:
                start()
            elif body.running is False:
                stop_resident()
        except (ResidentError, OSError) as exc:
            raise HTTPException(status_code=500, detail=error_detail(exc)) from exc
        return _view()


def _view() -> dict[str, Any]:
    host = resident() if supported() else None
    return {
        "available": supported(), "running": host is not None,
        # Stopping it then closes the very page that asks for it.
        "serves_this_page": host is not None and host.pid == os.getpid(),
        "at_login": supported() and starts_at_login(),
    }


__all__ = ["add_background_routes"]
