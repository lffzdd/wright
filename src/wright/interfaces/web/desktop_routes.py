"""What the desktop app asks for beside the page: what runs on this machine, and what there is to tell about it."""

from __future__ import annotations

import os
import threading
from collections.abc import Callable, Iterable
from typing import Any

from fastapi import APIRouter, Request

from ..background.sessions import RunningSession, running_sessions
from ..i18n import get_locale
from .phone_notices import PhoneNotices


def create_desktop_router(
    require: Callable[[Request], None], sessions: Callable[[], Iterable[RunningSession]] = running_sessions,
    *, reminders: Callable[[], list[dict[str, Any]]] = list,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    found: list[RunningSession] = []
    notices = PhoneNotices(lambda: found)
    lock = threading.Lock()

    @router.post("/desktop/look")
    def look(request: Request) -> dict[str, Any]:
        """The sessions that run, whether this console runs them, and what happened since the last look."""
        require(request)
        with lock:
            found[:] = sessions()
            return {
                "sessions": [{**item.to_dict(), "own": item.owner.pid == os.getpid()} for item in found],
                "notices": [*notices.look(), *reminders()],
                "language": get_locale(),
            }

    return router


__all__ = ["create_desktop_router"]
