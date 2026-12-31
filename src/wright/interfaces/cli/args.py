"""Wright command-line arguments.

Parsing stops at an argparse namespace. ``runtime_config_from_args`` is the
CLI adapter that turns that namespace into ``RuntimeConfig``. The application
assembler receives the config and does not parse CLI data.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ... import __version__
from ...application.composition.runtime_config import RuntimeConfig
from ..i18n import t

BACKGROUND_WAIT_SECONDS = 600.0


def parse_cli_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=t("cli.help.description"), epilog=t("cli.help.commands"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("task", nargs="?", default=None, metavar="TASK", help=t("cli.help.task"))
    parser.add_argument("--version", action="version", version=f"wright {__version__}")
    parser.add_argument("--doctor", action="store_true", help=t("cli.help.doctor"))
    sandbox_group = parser.add_mutually_exclusive_group()
    sandbox_group.add_argument("--sandbox-setup", action="store_true", help=t("cli.help.sandbox_setup"))
    sandbox_group.add_argument("--sandbox-cleanup", action="store_true", help=t("cli.help.sandbox_cleanup"))
    sandbox_group.add_argument("--sandbox-status", action="store_true", help=t("cli.help.sandbox_status"))
    parser.add_argument("--chatgpt-login", action="store_true", help=t("cli.help.chatgpt_login"))
    parser.add_argument("--chatgpt-logout", action="store_true", help=t("cli.help.chatgpt_logout"))
    parser.add_argument("--chatgpt-status", action="store_true", help=t("cli.help.chatgpt_status"))
    parser.add_argument("--execution-mode", choices=("sandbox", "host"), default=None, help=t("cli.help.execution_mode"))
    once = parser.add_argument_group(t("cli.help.once"))
    once.add_argument("-p", "--prompt", nargs="?", const="", metavar="TEXT", default=None, help=t("cli.help.prompt"))
    once.add_argument("--output", choices=("text", "json", "stream-json"), default="text", help=t("cli.help.output"))
    once.add_argument("--json-schema", metavar="SCHEMA", default=None, help=t("cli.help.json_schema"))
    once.add_argument("--max-steps", type=int, default=None, metavar="N", help=t("cli.help.max_steps"))
    once.add_argument(
        "--background-wait", type=float, default=BACKGROUND_WAIT_SECONDS, metavar="SECONDS",
        help=t("cli.help.background_wait"),
    )
    access = parser.add_argument_group(t("cli.help.access"))
    access.add_argument(
        "--permission-mode", choices=("default", "acceptEdits", "auto", "bypass", "plan"), default=None,
        help=t("cli.help.permission_mode"),
    )
    access.add_argument("--allow", action="append", default=[], metavar="RULE", help=t("cli.help.allow"))
    access.add_argument("--deny", action="append", default=[], metavar="RULE", help=t("cli.help.deny"))
    access.add_argument("--add-dir", action="append", default=[], metavar="DIR", help=t("cli.help.add_dir"))
    resume_group = parser.add_mutually_exclusive_group()
    resume_group.add_argument(
        "--resume",
        nargs="?",
        const="",
        metavar="SESSION_ID",
        help=t("cli.help.resume"),
    )
    resume_group.add_argument(
        "-c",
        "--continue",
        dest="continue_latest",
        action="store_true",
        help=t("cli.help.continue"),
    )
    parser.add_argument("--bg", action="store_true", help=t("cli.help.bg"))
    parser.add_argument("--attach", action="append", default=[], metavar="FILE", help=t("cli.help.attach"))
    parser.add_argument("--fork-session", action="store_true", help=t("cli.help.fork_session"))
    parser.add_argument(
        "--no-session-persistence",
        action="store_true",
        help=t("cli.help.no_persistence"),
    )
    parser.add_argument(
        "--hooks-config",
        metavar="PATH",
        help=t("cli.help.hooks"),
    )
    parser.add_argument(
        "--workspace",
        type=Path,
        default=None,
        metavar="DIR",
        help=t("cli.help.workspace"),
    )
    parser.add_argument(
        "--ui",
        choices=("cli", "tui", "web", "headless", "acp"),
        default="web",
        help=t("cli.help.ui"),
    )
    parser.add_argument(
        "--automation-session",
        metavar="SESSION_ID",
        help=t("cli.help.automation_session"),
    )
    parser.add_argument(
        "--model",
        metavar="MODEL",
        help=t("cli.help.model"),
    )
    parser.add_argument("--work", metavar="NAME", help=t("cli.help.work"))
    parser.add_argument(
        "--transport",
        choices=("auto", "chat", "responses", "messages"),
        default=None,
        help=t("cli.help.transport"),
    )
    parser.add_argument(
        "--web-port",
        type=int,
        default=None,
        metavar="PORT",
        help=t("cli.help.web_port"),
    )
    parser.add_argument(
        "--web-capacity",
        type=int,
        default=4,
        metavar="N",
        help=t("cli.help.web_capacity"),
    )
    parser.add_argument(
        "--no-open",
        action="store_true",
        help=t("cli.help.no_open"),
    )
    # Given by the desktop app, which holds the other end of the standard input.
    parser.add_argument("--desktop", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--trust-project-mcp",
        action="store_true",
        help=t("cli.help.trust_mcp"),
    )
    parser.add_argument(
        "--environment",
        choices=("local", "worktree"),
        default=None,
        help=t("cli.help.environment"),
    )
    parser.add_argument(
        "--mode",
        choices=("coding", "general"),
        default="coding",
        help=t("cli.help.mode"),
    )
    parser.add_argument(
        "--with-rag",
        action="store_true",
        help=t("cli.help.rag"),
    )
    parser.add_argument(
        "--interface-language",
        choices=("en", "zh-CN"),
        default=None,
        metavar="LOCALE",
        help=t("cli.help.interface_language"),
    )
    args = parser.parse_args()
    _settle_task(parser, args)
    if args.max_steps is not None and args.max_steps < 1:
        parser.error("--max-steps must be at least 1")
    if not args.background_wait >= 0:
        parser.error("--background-wait must be at least 0")
    if args.prompt is None and (args.output != "text" or args.json_schema is not None or args.max_steps or args.background_wait != BACKGROUND_WAIT_SECONDS):
        parser.error("--output, --json-schema, --max-steps and --background-wait need --prompt")
    if args.prompt is None and args.ui == "headless" and (args.permission_mode or args.allow or args.deny or args.add_dir):
        parser.error(t("cli.access_interfaces"))
    if args.work and (args.resume is not None or args.continue_latest):
        parser.error(t("cli.work_new_only"))
    if args.work and args.prompt is None and not args.bg and args.ui not in {"cli", "tui", "acp"}:
        parser.error(t("cli.work_interfaces"))
    if args.fork_session and args.resume is None and not args.continue_latest:
        parser.error(t("cli.fork_needs_resume"))
    if args.fork_session and args.prompt is None and args.ui not in {"cli", "tui"}:
        parser.error(t("cli.fork_interfaces"))
    return args


def opens_interface(args: argparse.Namespace) -> bool:
    """Whether a person will use what this starts in their terminal, rather than get an answer from it."""
    once = (
        args.doctor, args.sandbox_setup, args.sandbox_cleanup, args.sandbox_status,
        args.chatgpt_login, args.chatgpt_logout, args.chatgpt_status, args.bg,
    )
    return args.prompt is None and args.ui in {"cli", "tui", "web"} and not any(once)


def _settle_task(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Decide whether the task on the command line starts an interface or is the prompt of a single run."""
    if args.task is not None and args.prompt:
        parser.error(t("cli.two_prompts", first=args.prompt, second=args.task))
    if args.task is not None and f"--{args.task}" in parser._option_string_actions:
        # A bare word such as doctor would otherwise be sent to the model.
        parser.error(t("cli.option_meant", word=args.task, option=f"--{args.task}"))
    if args.prompt == "":
        if args.task is None and sys.stdin is not None and sys.stdin.isatty():
            parser.error(t("cli.prompt_needed"))
        args.prompt, args.task = "-" if args.task is None else args.task, None
    if args.task is not None and not args.task.strip():
        args.task = None
    if args.task is not None and args.ui in {"headless", "acp"}:
        parser.error(t("cli.task_interfaces", ui=args.ui))
    if args.bg and (args.task is None or args.prompt is not None):
        parser.error(t("cli.bg_needs_task"))
    if args.attach and args.task is None and args.prompt is None:
        parser.error(t("cli.attach_needs_task"))


def runtime_config_from_args(args: argparse.Namespace) -> RuntimeConfig:
    """Translate an entry-point namespace once; assembly never parses CLI data."""
    hooks = getattr(args, "hooks_config", None)
    return RuntimeConfig(
        workspace=getattr(args, "workspace", None),
        execution_mode=getattr(args, "execution_mode", None),
        resume=getattr(args, "resume", None),
        continue_latest=bool(getattr(args, "continue_latest", False)),
        no_session_persistence=bool(getattr(args, "no_session_persistence", False)),
        hooks_config=Path(hooks) if hooks else None,
        model=getattr(args, "model", None),
        transport=getattr(args, "transport", None),
        trust_project_mcp=bool(getattr(args, "trust_project_mcp", False)),
        with_rag=bool(getattr(args, "with_rag", False)),
        mode=str(getattr(args, "mode", "coding") or "coding"),
    )


