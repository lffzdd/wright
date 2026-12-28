"""``wright background``: what runs without a terminal, and how to look at it, stop it and have it start at login."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import shlex
import sys
from pathlib import Path

from rich.console import Console
from rich.table import Table

from ...application.session.sharing import release_name
from ...core.background_hosts import live_hosts
from ...core.logger import log_file_path
from ...core.true_paths import resolved
from ..background.process import own_command
from ..background.resident import (
    ResidentError,
    console,
    set_boot_start,
    set_login_start,
    start,
    starts_at_boot,
    starts_at_login,
    stop_all,
    supervise,
    supported,
)
from ..background.sessions import (
    RunningSession,
    find_session,
    running_sessions,
    stop_session,
)
from ..i18n import t


def run_background_command(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="wright background", description=t("cli.background.help"))
    actions = parser.add_subparsers(dest="action", metavar="ACTION")
    actions.add_parser("list", help=t("cli.background.help.list")).add_argument("--json", action="store_true")
    actions.add_parser("start", help=t("cli.background.help.start")).add_argument("--json", action="store_true")
    for name in ("attach", "stop"):
        command = actions.add_parser(name, help=t(f"cli.background.help.{name}"))
        command.add_argument("session", nargs="?" if name == "stop" else None, metavar="SESSION_ID")  # type: ignore[arg-type]
    actions.add_parser("logs", help=t("cli.background.help.logs")).add_argument("-n", "--lines", type=int, default=40)
    actions.add_parser("login", help=t("cli.background.help.login")).add_argument("state", choices=("on", "off"))
    actions.add_parser("boot", help=t("cli.background.help.boot")).add_argument("state", choices=("on", "off"))
    actions.add_parser("run", help=t("cli.background.help.run")).add_argument("--workspace", type=Path)
    given = parser.parse_args(arguments)
    if not supported():
        print(t("background.unsupported"), file=sys.stderr)
        return 1
    if given.action == "run":
        return supervise(given.workspace)
    if given.action == "start":
        return _start(given.json)
    if given.action == "attach":
        return _attach(given.session)
    if given.action == "stop":
        return _stop(given.session)
    if given.action == "logs":
        return _logs(given.lines)
    if given.action == "login":
        return _login(given.state == "on")
    if given.action == "boot":
        return _boot(given.state == "on")
    return _list(bool(getattr(given, "json", False)))


def _list(as_json: bool) -> int:
    sessions = running_sessions()
    if as_json:
        print(json.dumps([item.to_dict() for item in sessions], ensure_ascii=False, indent=2))
        return 0
    host = console()
    print(t("cli.background.console", url=host.url, pid=host.pid) if host else t("cli.background.no_console"))
    starts = "boot_on" if starts_at_boot() else "login_on" if starts_at_login() else "login_off"
    print(t(f"cli.background.{starts}"))
    for old in {item.version for item in live_hosts() if item.version != release_name()}:
        print(t("cli.background.other_version", version=old, current=release_name()))
    if not sessions:
        print(t("cli.background.no_sessions"))
        return 0
    table = Table(box=None, pad_edge=False)
    for column in ("session", "state", "where", "project", "title"):
        table.add_column(t(f"cli.background.column.{column}"), no_wrap=column != "title", overflow="ellipsis")
    for item in sessions:
        table.add_row(item.owner.session_id, t(f"cli.background.state.{item.state}"), _where(item), item.project_root.name, item.title)
    print()
    Console(markup=False, highlight=False).print(table)
    return 0


def _where(item: RunningSession) -> str:
    if item.host is not None:
        return t("cli.background.where.background")
    return t(f"cli.background.where.{'web' if item.owner.interface == 'web' else 'terminal'}")


def _start(as_json: bool) -> int:
    """``as_json`` is what ``wright connect`` on another computer asks for: from no project in particular."""
    try:
        host = start(None if as_json else resolved(Path.cwd()))
    except (ResidentError, OSError) as exc:
        print(t("cli.background.not_started", log=log_file_path(), detail=exc), file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps({"url": host.url, "version": host.version}))
        return 0
    print(t("cli.background.console", url=host.url, pid=host.pid))
    if host.version != release_name():
        print(t("cli.background.other_version", version=host.version, current=release_name()))
    return 0


def _attach(name: str) -> int:
    found = find_session(name)
    if found is None:
        print(t("cli.background.unknown", session_id=name), file=sys.stderr)
        return 1
    command = [*own_command(), "--ui", "tui", "--resume", found.owner.session_id, "--workspace", str(found.project_root)]
    os.execv(command[0], command)


def _stop(name: str | None) -> int:
    if name is None:
        ended, left = stop_all()
        print(t("cli.background.stopped_all" if ended or left else "cli.background.nothing", count=ended))
        for host in left:
            print(t("cli.background.still_runs", pid=host.pid), file=sys.stderr)
        return 1 if left else 0
    found = find_session(name)
    if found is None:
        print(t("cli.background.unknown", session_id=name), file=sys.stderr)
        return 1
    if not stop_session(found):
        print(t("cli.background.still_runs", pid=found.owner.pid), file=sys.stderr)
        return 1
    print(t("cli.background.stopped", session_id=found.owner.session_id))
    return 0


def _logs(count: int) -> int:
    path = Path(log_file_path())
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    print("\n".join(lines[-max(1, count):]) or t("cli.background.no_log"))
    print(path, file=sys.stderr)
    return 0


def _login(on: bool) -> int:
    try:
        path = set_login_start(on)
    except OSError as exc:
        print(t("cli.hooks.not_saved", error=exc), file=sys.stderr)
        return 1
    print(t("cli.background.login_set" if on else "cli.background.login_unset", path=shlex.quote(str(path))))
    return 0


def _boot(on: bool) -> int:
    if sys.platform == "darwin":
        print(t("cli.background.boot_macos"), file=sys.stderr)
        return 1
    try:
        allowed = set_boot_start(on)
    except OSError as exc:
        print(t("cli.hooks.not_saved", error=exc), file=sys.stderr)
        return 1
    if not allowed:
        action = "enable-linger" if on else "disable-linger"
        print(t("cli.background.boot_refused", command=f"sudo loginctl {action} {shlex.quote(getpass.getuser())}"), file=sys.stderr)
        return 1
    print(t("cli.background.boot_set" if on else "cli.background.boot_unset"))
    return 0


__all__ = ["run_background_command"]
