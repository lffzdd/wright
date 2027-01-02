"""Start the interface the command line asks for.

``main`` imports this after parsing, so ``--version``, ``--help`` and usage
errors do not wait for the agent. Each branch imports its own interface for the
same reason: a one-shot run needs neither Textual nor FastAPI.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .application.composition.runtime import load_env
from .core.own_environment import leave_own_environment
from .core.true_paths import resolved
from .interfaces.cli.args import runtime_config_from_args
from .interfaces.i18n import t

# The desktop app asks for a folder then. The home folder is no project: looking through it takes minutes.
NO_PROJECT_YET = 3


def launch(args: argparse.Namespace) -> None:
    if args.desktop and args.workspace is None:
        from .interfaces.background.resident import last_project

        args.workspace = last_project()
        if args.workspace is None:
            raise SystemExit(NO_PROJECT_YET)
    workspace = resolved(args.workspace or Path.cwd())
    load_env(workspace)
    leave_own_environment(os.environ, workspace)
    if args.chatgpt_login or args.chatgpt_logout or args.chatgpt_status:
        import json

        from .application.composition.settings import chatgpt_service, model_directory
        from .domain.gateway.chatgpt import ChatGPTAuthError

        service = chatgpt_service()
        try:
            if args.chatgpt_login:
                print(t("cli.chatgpt.consent"), file=sys.stderr)
                result = service.login_loopback(
                    on_url=lambda url: print(t("cli.chatgpt.url", url=url), file=sys.stderr, flush=True),
                )
                # The sign-in may unlock OpenAI; fetch its models for the pickers.
                model_directory().refresh("openai")
            elif args.chatgpt_logout:
                result = service.logout()
            else:
                result = service.status()
        except ChatGPTAuthError as exc:
            raise SystemExit(str(exc)) from exc
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if args.sandbox_setup or args.sandbox_cleanup or args.sandbox_status:
        import json

        from .infrastructure.runtime.sandbox import LocalSandboxControl
        control = LocalSandboxControl()
        result = control.status() if args.sandbox_status else control.initialize(cleanup=args.sandbox_cleanup)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if args.doctor:
        from .application.composition.doctor import ERROR, diagnose

        checks = diagnose(workspace)
        for check in checks:
            print(f"{t('cli.doctor.' + check.status):<8} {check.name:<9} {check.detail}")
        raise SystemExit(1 if any(check.status == ERROR for check in checks) else 0)
    if args.prompt is not None:
        from .interfaces.oneshot import run_once

        raise SystemExit(run_once(args))
    if args.ui != "headless":
        from .interfaces.start_permissions import start_permissions

        args.start_permissions = start_permissions(args)
    if args.bg:
        from .interfaces.background.task import run_in_background

        raise SystemExit(run_in_background(args))
    if args.ui == "web":
        try:
            from .interfaces.web.server import run_web
        except ImportError as exc:
            raise SystemExit(t("cli.web_missing", reason=exc)) from exc
        run_web(args)
        return
    if args.ui == "headless":
        from .interfaces.headless import run_headless_host

        try:
            run_headless_host(
                runtime_config_from_args(args),
                source_session_id=args.automation_session,
            )
        except KeyboardInterrupt:
            return
        return
    if args.ui == "cli" and sys.stdin.isatty():
        from .application.composition.updates import newer_version

        if newer := newer_version():
            print(t("cli.update.notice", version=newer), file=sys.stderr)
    if args.ui == "acp":
        from .interfaces.acp import run_acp

        run_acp(args)
        return
    # A fullscreen app only makes sense on an interactive terminal. Keep the
    # default pleasant for people while preserving text behavior for scripts.
    if args.ui == "tui" and sys.stdin.isatty() and sys.stdout.isatty():
        from .interfaces.tui.terminal import configure_terminal

        configure_terminal(os.environ, sys.platform)
        from .interfaces.tui.app import run_tui

        run_tui(args)
        return
    from .interfaces.cli.console import run_console

    run_console(args)


__all__ = ["launch"]
