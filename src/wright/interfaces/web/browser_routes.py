"""HTTP adapter for connecting Wright to the browser the user works in."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from ...application.composition.user_browser import UserBrowserSetup
from .errors import error_detail

BASE = "/settings/browser"


def add_browser_routes(router: APIRouter, auth: Any) -> None:
    setup = UserBrowserSetup()

    @router.get(BASE)
    def read_browser(_: None = auth) -> dict[str, Any]:
        return setup.view()

    @router.post(BASE)
    def set_up_browser(_: None = auth) -> dict[str, Any]:
        return _write(setup.install)

    @router.delete(BASE)
    def remove_browser(_: None = auth) -> dict[str, Any]:
        return _write(setup.remove)


def _write(change: Any) -> dict[str, Any]:
    try:
        return change()
    except OSError as exc:
        raise HTTPException(status_code=500, detail=error_detail(exc)) from exc


__all__ = ["add_browser_routes"]
