"""Finish the work of a terminal that was left, then end."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Protocol

from ...application.session.sharing import release_name
from ...core.background_hosts import BackgroundHost
from ...core.logger import get_logger
from ..stop_signals import StopSignals

logger = get_logger(__name__)

# Work often follows work, such as a turn after the end of a command. Quiet for this long means done.
_SETTLE_SECONDS = 3.0
_POLL_SECONDS = 0.5
# Commands that never end, such as one that watches files, do not hold the process for ever.
_COMMANDS_SECONDS = 3600.0


class Works(Protocol):
    def working_sessions(self) -> list[dict[str, str]]: ...


def stay(directory: Any, project_root: Path, *, commands_seconds: float = _COMMANDS_SECONDS) -> None:
    """Run what the sessions here still have to do, with their questions waiting for whoever joins them.

    Called on the main thread once no interface is left. The caller closes the sessions afterwards.
    """
    signals = StopSignals(second_kills=True)
    with BackgroundHost("session", project_root, version=release_name()) as host:
        idle_since = commands_since = None
        while not signals.received:
            working = directory.working_sessions()
            host.set_working(working)
            now = time.monotonic()
            idle_since = None if working else idle_since or now
            if idle_since is not None and now - idle_since >= _SETTLE_SECONDS:
                break
            only_commands = bool(working) and all(
                directory.get(item["session_id"]).service.waits_only_for_commands() for item in working
            )
            commands_since = (commands_since or now) if only_commands else None
            if commands_since is not None and now - commands_since >= commands_seconds:
                logger.info("commands still ran after %s seconds; they end now", commands_seconds)
                break
            time.sleep(_POLL_SECONDS)


__all__ = ["stay"]
