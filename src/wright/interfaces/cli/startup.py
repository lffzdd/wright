"""What the terminal says when a session cannot be opened, or was left."""

from __future__ import annotations

import argparse
import shlex
from pathlib import Path
from typing import Any

from ...application.composition.settings import load_settings, model_directory
from ...application.session.directory import SessionDirectoryError
from ...application.session_runtime.errors import SessionServiceError
from ...core.paths import wright_home
from ..i18n import error_text, t

_SHOWN_CHOICES = 5


def open_error_text(exc: SessionDirectoryError | SessionServiceError, workspace: Path) -> str:
    """The reason, and for a missing model what to do about it."""
    if getattr(exc, "kind", "") != "no_model":
        return error_text(exc)
    choices = model_directory().choices(load_settings(workspace).llm)
    if not choices:
        return t("cli.no_model", env_file=str(wright_home() / ".env"))
    return t("cli.no_model_choices", choices="\n".join(f"  {name}" for name in choices[:_SHOWN_CHOICES]), model=choices[0])


def joined_text(opened: Any) -> str:
    """What it means that this session is shown here and runs in another process."""
    return t("session.joined", interface=opened.owner.interface, pid=opened.owner.pid)


def still_running_elsewhere(directory: Any, session_id: str) -> bool:
    """Whether leaving this session does not end it."""
    return directory.runs_elsewhere(session_id)


def session_saved_text(args: argparse.Namespace, session_id: str, ui: str) -> str:
    """How to come back to the session that was just left."""
    command = ["wright", "--ui", ui, "--resume", session_id]
    if getattr(args, "workspace", None):
        command += ["--workspace", str(args.workspace)]
    return t("cli.session_saved", command=shlex.join(command))


__all__ = ["joined_text", "open_error_text", "session_saved_text"]
