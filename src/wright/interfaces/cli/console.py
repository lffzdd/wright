"""The plain terminal interface: a renderer, a prompter and the REPL over one session."""

from __future__ import annotations

import argparse
from pathlib import Path

from ...application.composition.model_sdk import preload_model_sdk
from ...application.session.directory import SessionDirectory, SessionDirectoryError
from ..i18n import t
from ..interaction import InteractionHub
from ..rendering.attach import attach_renderer
from .args import runtime_config_from_args
from .console_renderer import ConsoleRenderer
from .prompter import ConsolePrompter
from .repl import Repl
from .resume_select import choose_resume_session


def run_console(args: argparse.Namespace) -> None:
    renderer = ConsoleRenderer()
    hub = InteractionHub()
    prompter = ConsolePrompter(renderer)
    config = runtime_config_from_args(args)
    workspace = Path(config.workspace or Path.cwd()).expanduser().resolve()
    directory = SessionDirectory(workspace, base_args=args)
    try:
        opened = directory.open(
            environment=getattr(args, "environment", None),
            model=config.model,
            resume=getattr(args, "resume", None),
            continue_latest=config.continue_latest,
            interaction_broker=hub,
            resume_chooser=choose_resume_session,
        )
    except SessionDirectoryError as exc:
        raise SystemExit(str(exc)) from exc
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
    print(t("cli.session_saved", session_id=opened.session_id))


__all__ = ["run_console"]
