"""The plain terminal interface: a renderer, a prompter and the REPL over one session."""

from __future__ import annotations

import argparse
from pathlib import Path

from ...application.composition.model_sdk import preload_model_sdk
from ...application.session.directory import SessionDirectory, SessionDirectoryError
from ..interaction import InteractionHub
from ..rendering.attach import attach_renderer
from .args import runtime_config_from_args
from .console_renderer import ConsoleRenderer
from .prompter import ConsolePrompter
from .repl import Repl
from .resume_select import choose_resume_session
from .startup import open_error_text, session_saved_text


def run_console(args: argparse.Namespace) -> None:
    renderer = ConsoleRenderer()
    hub = InteractionHub()
    prompter = ConsolePrompter(renderer)
    config = runtime_config_from_args(args)
    workspace = Path(config.workspace or Path.cwd()).expanduser().resolve()
    try:
        directory = SessionDirectory(workspace, base_args=args)
        opened = directory.open(
            environment=getattr(args, "environment", None),
            model=config.model,
            resume=getattr(args, "resume", None),
            continue_latest=config.continue_latest,
            interaction_broker=hub,
            resume_chooser=choose_resume_session,
        )
    except SessionDirectoryError as exc:
        raise SystemExit(open_error_text(exc, workspace)) from exc
    listener_id = attach_renderer(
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
    )
    preload_model_sdk(workspace, model=config.model, transport=config.transport)
    try:
        repl.run()
    finally:
        directory.shutdown()
    if not config.no_session_persistence:
        print(session_saved_text(args, repl.service.session_id, "cli"))


__all__ = ["run_console"]
