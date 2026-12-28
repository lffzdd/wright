"""``wright --bg TASK``: a session that starts without a terminal, and is joined when somebody wants to look."""

from __future__ import annotations

import argparse
import json
import os
import select
import signal
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

from ...application.session.directory import SessionDirectory, SessionDirectoryError
from ...application.session_runtime.errors import SessionServiceError
from ...core.true_paths import resolved
from ..cli.startup import open_error_text
from ..first_message import first_message
from ..i18n import t
from ..interaction import InteractionHub
from ..session_operations import session_operations
from .goodbye import left_text
from .process import spawn
from .resident import supported
from .stay import stay

_REPLY = "WRIGHT_BACKGROUND_REPLY_FD"
_START_SECONDS = 60.0


def run_in_background(args: argparse.Namespace) -> int:
    """Start the task apart from this terminal and say how to get back to it; in that process, do it."""
    if number := os.environ.pop(_REPLY, ""):
        return _host(args, int(number))
    if not supported():
        raise SystemExit(t("background.unsupported"))
    answer, reply = os.pipe()
    process = spawn(sys.argv[1:], Path.cwd(), extra={_REPLY: str(reply)}, pass_fds=(reply,))
    os.close(reply)
    ready, _, _ = select.select([answer], [], [], _START_SECONDS)
    with os.fdopen(answer, encoding="utf-8") as stream:
        said = json.loads(stream.readline() or "{}") if ready else {}
    if "session_id" not in said:
        if process.poll() is None:
            process.send_signal(signal.SIGTERM)
        raise SystemExit(said.get("error") or t("background.task_not_started"))
    print(left_text([said["session_id"]]))
    return 0


def _host(args: argparse.Namespace, number: int) -> int:
    os.set_inheritable(number, False)
    workspace = resolved(args.workspace or Path.cwd())
    directory: Any = None
    with os.fdopen(number, "w", encoding="utf-8") as reply:
        try:
            message = first_message(args)
            assert message is not None
            directory = SessionDirectory(workspace, base_args=args, interface="background", operations=session_operations)
            opened = directory.open(
                environment=args.environment, model=args.model, resume=args.resume, continue_latest=args.continue_latest,
                interaction_broker=InteractionHub(), fork=args.fork_session,
            )
            service = opened.service
            if not opened.attached:
                service.start()
            service.submit(
                message.text, uuid4().hex, message.store_images(service), message.store_documents(service), references=[],
            )
        except (SessionDirectoryError, SessionServiceError, SystemExit) as exc:
            error = str(exc) if isinstance(exc, SystemExit) else open_error_text(exc, workspace)
            reply.write(json.dumps({"error": error}) + "\n")
            reply.flush()
            if directory is not None:
                directory.shutdown()
            return 1
        reply.write(json.dumps({"session_id": opened.session_id}) + "\n")
    try:
        stay(directory, workspace)
    finally:
        directory.shutdown()
    return 0


__all__ = ["run_in_background"]
