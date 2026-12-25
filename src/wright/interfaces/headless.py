"""Explicit local-only host for persisted durable automations.

Headless execution has no terminal collector. Permission and ask_user fail
closed instead of waiting on a prompt nobody can answer.
"""

from __future__ import annotations

import os
import signal
import threading
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from ..application.composition.runtime import (
    RuntimeAssemblyError,
    RuntimeConfig,
    assemble_runtime,
    shutdown_runtime,
)
from ..application.composition.stores import project_checkpoints, project_session_links
from ..application.session.sharing import release_name
from ..application.session_runtime.interaction import DeniedPrompter
from ..core.true_paths import resolved
from ..domain.gateway.session_links import SessionOwnedError, SessionOwner
from ..domain.model.session.errors import CheckpointError
from .i18n import error_text, t


def run_headless_host(
    config: RuntimeConfig,
    *,
    source_session_id: str | None = None,
    stop_event: threading.Event | None = None,
) -> None:
    """Run one opened project's persisted automations until explicitly stopped."""
    claim = None
    project = resolved(config.workspace or Path.cwd())
    if config.continue_latest:
        try:
            latest = project_checkpoints(project).load_latest().session_id
        except CheckpointError as exc:
            raise SystemExit(error_text(exc)) from exc
        config = replace(config, resume=latest, continue_latest=False)
    if config.resume:
        try:
            claim = project_session_links(project).claim(config.resume)
            # Without an address: this host has nobody to show the session to, and says so to others.
            claim.publish(SessionOwner(
                session_id=config.resume, pid=os.getpid(), interface="headless", execution_root=str(project),
                address="", token="",
                version=release_name(), started_at=datetime.now(timezone.utc).isoformat(),
            ))
        except SessionOwnedError as exc:
            raise SystemExit(t("headless.session_open", session_id=config.resume)) from exc
    try:
        runtime = assemble_runtime(
            config,
            prompter=DeniedPrompter(),
            start_automation=False,
            automation_session_id=source_session_id,
        )
    except RuntimeAssemblyError as exc:
        raise SystemExit(error_text(exc)) from exc
    host = runtime.application_host
    if host is None:
        raise RuntimeError("headless runtime has no application host")
    stop = stop_event or threading.Event()
    if stop_event is None:
        _stop_on_signal(stop)
    try:
        host.start()
        print(
            f"Wright headless host running for {runtime.project_context.execution_root}; "
            "press Ctrl-C to stop",
            flush=True,
        )
        if not host.snapshot().runs_jobs:
            print(t("headless.standing_by"), flush=True)
        while not stop.wait(0.5):  # a bounded wait lets Windows deliver signals
            pass
    finally:
        shutdown_runtime(runtime)
        if claim is not None:
            claim.release()


def _stop_on_signal(stop: threading.Event) -> None:
    """End like Ctrl-C also when a service manager or a closed terminal ends the host. A second signal kills."""
    names = [name for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name)]

    def handle(*_: object) -> None:
        for name in names:
            signal.signal(getattr(signal, name), signal.SIG_DFL)
        stop.set()

    for name in names:
        signal.signal(getattr(signal, name), handle)
