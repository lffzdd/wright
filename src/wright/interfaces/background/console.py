"""The web console without its terminal: listed as running, and ending by itself when nobody needs it."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ...application.session.sharing import release_name
from ...core.background_hosts import BackgroundHost, take_interrupted
from ...core.logger import get_logger
from .resident import RESIDENT

logger = get_logger(__name__)

_POLL_SECONDS = 1.0
# Someone who closed the window may well open the page again.
_UNUSED_SECONDS = 600.0
# Work that was cut off longer ago than this is left as it is.
_RESUME_SECONDS = 24 * 3600.0


class ConsoleKeeper:
    """Follows a console from the moment it has no terminal."""

    def __init__(
        self, manager: Any, project_root: Path, url: str, *,
        in_use: Callable[[], bool], end: Callable[[], None], unused_seconds: float = _UNUSED_SECONDS,
    ) -> None:
        self._manager = manager
        self._project_root = project_root
        self._url = url
        self._in_use = in_use
        self._end = end
        self._unused_seconds = unused_seconds
        self._supervisor = _take_supervisor()
        self._host: BackgroundHost | None = None
        self._stop = threading.Event()

    @property
    def resident(self) -> bool:
        """Started to stay, by ``wright background start`` or at login."""
        return self._supervisor != 0

    def begin(self) -> None:
        if self.resident:
            self._manager.resume_interrupted(take_interrupted(_RESUME_SECONDS))
        self._host = BackgroundHost(
            "console", self._project_root, version=release_name(), resident=self.resident, url=self._url,
        )
        threading.Thread(target=self._watch, name="console-keeper", daemon=True).start()

    def _watch(self) -> None:
        assert self._host is not None
        used = time.monotonic()
        while not self._stop.wait(_POLL_SECONDS):
            try:
                working = self._manager.working_sessions()
                self._host.set_working(working)
                if self.resident:
                    if os.getppid() != self._supervisor:  # killed; whoever starts the next one must not find two
                        self._end()
                        return
                    continue
                if working or self._in_use() or self._manager.has_schedules():
                    used = time.monotonic()
                elif time.monotonic() - used >= self._unused_seconds:
                    logger.info("nobody used the console without a terminal; it ends")
                    self._end()
                    return
            except Exception:
                logger.exception("could not look after the console")

    def close(self) -> None:
        """The sessions are saved and closed: nothing is left to be continued by another process."""
        self._stop.set()
        if self._host is not None:
            self._host.close()


def _take_supervisor() -> int:
    """The process that started this one to stay, or 0. Taken out, so that no command of the agent sees it."""
    number = os.environ.pop(RESIDENT, "")
    return int(number) if number.isdigit() else 0


__all__ = ["ConsoleKeeper"]
