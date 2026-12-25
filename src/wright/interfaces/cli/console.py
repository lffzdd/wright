"""The plain terminal interface: a renderer, a prompter and the REPL over one session."""

from __future__ import annotations

import argparse
import sys
from contextlib import nullcontext
from pathlib import Path

from ...application.composition.model_sdk import preload_model_sdk
from ...application.composition.settings import load_settings
from ...application.session.directory import SessionDirectory, SessionDirectoryError
from ...application.session_runtime.errors import SessionServiceError
from ...core.logger import drawn_terminal
from ...core.true_paths import resolved
from ..first_message import first_message
from ..i18n import error_text, t
from ..interaction import InteractionHub
from ..lost_terminal import end_with_terminal
from ..rendering.attach import attach_renderer
from ..rendering.notify import TurnNotifier
from ..session_operations import session_operations
from .args import runtime_config_from_args
from .console_renderer import ConsoleRenderer
from .first_model import open_with_model
from .prompter import ConsolePrompter
from .repl import Repl
from .resume_select import choose_resume_session
from .startup import open_error_text, session_saved_text, still_running_elsewhere


def _write_terminal(sequence: str) -> None:
    # Not sys.stdout, which the input line may have replaced to keep its place on screen.
    stream = sys.__stdout__
    if stream is not None:
        stream.write(sequence)
        stream.flush()


def run_console(args: argparse.Namespace) -> None:
    end_with_terminal()
    first = first_message(args)
    renderer = ConsoleRenderer()
    hub = InteractionHub()
    prompter = ConsolePrompter(renderer)
    config = runtime_config_from_args(args)
    workspace = resolved(config.workspace or Path.cwd())
    try:
        directory = SessionDirectory(workspace, base_args=args, interface="cli", operations=session_operations)
        opened = open_with_model(lambda: directory.open(
            environment=getattr(args, "environment", None),
            model=config.model,
            resume=getattr(args, "resume", None),
            continue_latest=config.continue_latest,
            interaction_broker=hub,
            resume_chooser=choose_resume_session,
            fork=bool(getattr(args, "fork_session", False)),
        ), workspace)
    except SessionDirectoryError as exc:
        raise SystemExit(open_error_text(exc, workspace)) from exc
    if sys.stdout.isatty():
        renderer.notifier = TurnNotifier(_write_terminal, load_settings(workspace).ui.terminal_notifications)
    joined = opened if opened.attached else None
    if joined is not None and config.model:
        try:
            joined.service.set_model(config.model)
        except SessionServiceError as exc:
            renderer.on_system_notice(error_text(exc))
    listener_id = None if joined is not None else attach_renderer(
        opened.publisher, renderer, session=opened.runtime.session_state,
    )
    repl = Repl(
        opened.runtime,
        prompter=prompter,
        renderer=renderer,
        service=opened.service,
        directory=directory,
        resume_chooser=choose_resume_session,
        listener_id=listener_id,
        joined=joined,
        first=first,
    )
    preload_model_sdk(workspace, model=config.model, transport=config.transport)
    try:
        # Piped output is read by a program or later; there the warnings stay.
        with drawn_terminal(full_screen=False) if sys.stdout.isatty() else nullcontext():
            repl.run()
    finally:
        left_running = still_running_elsewhere(directory, repl.service.session_id)
        directory.shutdown()
    if left_running:
        print(t("session.left", session_id=repl.service.session_id))
    elif not config.no_session_persistence:
        print(session_saved_text(args, repl.service.session_id, "cli"))


__all__ = ["run_console"]
