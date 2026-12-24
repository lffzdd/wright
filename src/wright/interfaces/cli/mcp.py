"""``wright mcp``: add, list, check, switch and remove MCP servers.

``add`` also takes the lines that server instructions give for other agents:
``add NAME -- PROGRAM ARGS``, ``add --transport http NAME URL`` and
``add NAME --url URL``. ``add-json`` takes their ``mcpServers`` blocks.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import sys
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from ...application.composition.runtime import load_env
from ...application.composition.settings import check_mcp_connection, mcp_config_service
from ...application.workspace.mcp_config import McpConfigError, McpConfigService
from ...core.true_paths import resolved
from ...domain.model.mcp import MCP_TRANSPORTS, mcp_transport
from ..i18n import t

_SCOPES = ("user", "project")
_URL = re.compile(r"^(https?://|\$\{)")


def _parser() -> tuple[argparse.ArgumentParser, argparse.ArgumentParser]:
    parser = argparse.ArgumentParser(prog="wright mcp", description=t("cli.mcp.help"))
    actions = parser.add_subparsers(dest="action", required=True, metavar="ACTION")
    listing = actions.add_parser("list", help=t("cli.mcp.help.list"))
    listing.add_argument("--json", action="store_true", help=t("cli.plugin.help.json"))
    add = actions.add_parser(
        "add", help=t("cli.mcp.help.add"), usage="wright mcp add [OPTIONS] NAME (URL | [--] PROGRAM [ARGS...])",
        description=t("cli.mcp.help.add"), epilog=t("cli.mcp.help.add_examples"),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    add.add_argument("target", nargs="*", metavar="NAME", help=argparse.SUPPRESS)
    add.add_argument("-t", "--transport", choices=MCP_TRANSPORTS, help=t("cli.mcp.help.transport"))
    add.add_argument("-e", "--env", action="append", default=[], metavar="KEY=VALUE", help=t("cli.mcp.help.env"))
    add.add_argument("-H", "--header", action="append", default=[], metavar="'NAME: VALUE'", help=t("cli.mcp.help.header"))
    add.add_argument("--url", help=argparse.SUPPRESS)
    add.add_argument("--bearer-token-env-var", metavar="NAME", help=t("cli.mcp.help.bearer"))
    add.add_argument("--timeout", type=float, metavar="SECONDS", help=t("cli.mcp.help.timeout"))
    add.add_argument("--startup-timeout", type=float, metavar="SECONDS", help=t("cli.mcp.help.startup_timeout"))
    pasted = actions.add_parser("add-json", help=t("cli.mcp.help.add_json"))
    pasted.add_argument("name", metavar="NAME", nargs="?", default="", help=t("cli.mcp.help.json_name"))
    pasted.add_argument("json", metavar="JSON", help=t("cli.mcp.help.json"))
    for action in (add, pasted):
        action.add_argument("--no-check", action="store_true", help=t("cli.mcp.help.no_check"))
    check = actions.add_parser("check", help=t("cli.mcp.help.check"))
    check.add_argument("name", metavar="NAME", nargs="?", default="")
    found = [check]
    for name in ("login", "enable", "disable", "remove"):
        found.append(actions.add_parser(name, help=t(f"cli.mcp.help.{name}")))
        found[-1].add_argument("name", metavar="NAME")
    trust = actions.add_parser("trust", help=t("cli.mcp.help.trust"))
    trust.add_argument("name", metavar="NAME", nargs="*")
    trust.add_argument("--all", action="store_true", help=t("cli.mcp.help.trust_all"))
    actions.add_parser("distrust", help=t("cli.mcp.help.distrust")).add_argument("name", metavar="NAME", nargs="+")
    for action in (add, pasted):
        action.add_argument("-s", "--scope", choices=_SCOPES, default="user", help=t("cli.mcp.help.scope"))
    for action in found:
        action.add_argument("-s", "--scope", choices=_SCOPES, default=None, help=t("cli.mcp.help.scope_of"))
    return parser, add


def run_mcp_command(arguments: list[str]) -> int:
    parser, add = _parser()
    program: list[str] = []
    if arguments[:1] == ["add"]:
        options, program = _split_program(arguments[1:], add)
        arguments = ["add", *options]
    args = parser.parse_args(arguments)
    root = resolved(Path.cwd())
    try:
        service = mcp_config_service(root)
        return _ACTIONS[args.action](args, service, root, program)
    except (ValueError, OSError) as exc:
        print(t("cli.mcp.failed", error=exc), file=sys.stderr)
        return 1


def _split_program(words: list[str], parser: argparse.ArgumentParser) -> tuple[list[str], list[str]]:
    """Wright's own options and name, then the program with its arguments, whose options are not Wright's."""
    if "--" in words:
        cut = words.index("--")
        return words[:cut], words[cut + 1:]
    known = parser._option_string_actions
    named, index = False, 0
    while index < len(words):
        word = words[index]
        if word.startswith("-") and len(word) > 1:
            option = known.get(word)
            index += 2 if option is not None and option.nargs is None else 1
            continue
        if named and not _URL.match(word):
            return words[:index], words[index:]
        named = True
        index += 1
    return words, []


def _add(args: argparse.Namespace, service: McpConfigService, root: Path, program: list[str]) -> int:
    name, *rest = args.target or [""]
    url, *more = [*rest, *([args.url] if args.url else [])] or [""]
    if not name or more or bool(url) == bool(program):
        raise McpConfigError(t("cli.mcp.add_what"))
    if url:
        if args.env:
            raise McpConfigError(t("cli.mcp.env_is_local"))
        headers = dict(_pair(text, ":", "--header") for text in args.header)
        if args.bearer_token_env_var:
            headers["Authorization"] = f"Bearer ${{{args.bearer_token_env_var}}}"
        remote = "sse" if url.split("?")[0].rstrip("/").endswith("/sse") else "http"
        entry: dict[str, Any] = {"type": args.transport or remote, "url": url, "headers": headers}
        if entry["type"] == "stdio":
            raise McpConfigError(t("cli.mcp.url_not_stdio"))
    else:
        if args.header or args.bearer_token_env_var or args.transport in {"http", "sse"}:
            raise McpConfigError(t("cli.mcp.program_not_http"))
        entry = {"type": "stdio", "command": program[0], "args": program[1:],
                 "env": dict(_pair(text, "=", "--env") for text in args.env)}
    entry.update({key: value for key in ("timeout", "startup_timeout") if (value := getattr(args, key)) is not None})
    return _save({name: entry}, args, service, root)


def _pair(text: str, separator: str, option: str) -> tuple[str, str]:
    name, found, value = text.partition(separator)
    if not found or not name.strip():
        raise McpConfigError(t("cli.mcp.pair", option=option, form="KEY=VALUE" if separator == "=" else "NAME: VALUE"))
    return name.strip(), value if separator == "=" else value.strip()


def _add_json(args: argparse.Namespace, service: McpConfigService, root: Path, _program: list[str]) -> int:
    text = sys.stdin.read() if args.json == "-" else args.json
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise McpConfigError(t("cli.mcp.not_json", reason=exc)) from exc
    if isinstance(data, Mapping) and isinstance(data.get("mcpServers"), Mapping):
        servers = dict(data["mcpServers"])
        if args.name and len(servers) == 1:
            servers = {args.name: next(iter(servers.values()))}
        elif args.name:
            raise McpConfigError(t("cli.mcp.many_names"))
    elif args.name:
        servers = {args.name: data}
    else:
        raise McpConfigError(t("cli.mcp.json_needs_name"))
    if not servers or not all(isinstance(entry, Mapping) for entry in servers.values()):
        raise McpConfigError(t("cli.mcp.json_no_server"))
    return _save(servers, args, service, root)


def _save(servers: Mapping[str, Mapping[str, Any]], args: argparse.Namespace, service: McpConfigService, root: Path) -> int:
    taken = {row["name"] for row in service.describe()["servers"] if row["scope"] == args.scope}
    for name in servers:
        if name in taken:
            raise McpConfigError(t("cli.mcp.exists", name=name, scope=args.scope))
    for name, entry in servers.items():
        service.save(args.scope, name, {**entry, "transport": mcp_transport(entry)})
        print(t("cli.mcp.added", name=name, path=service.store.path(args.scope)))
    if not args.no_check:
        # The server is set up either way; what the check finds is for the person.
        _check_all([(args.scope, name) for name, entry in servers.items() if entry.get("enabled") is not False], root)
    return 0


def _list(args: argparse.Namespace, service: McpConfigService, _root: Path, _program: list[str]) -> int:
    view = service.describe()
    if args.json:
        print(json.dumps(view, ensure_ascii=False, indent=2))
        return 0
    for file in view["files"].values():
        if file["error"]:
            print(file["error"], file=sys.stderr)
    if not view["servers"]:
        print(t("cli.mcp.none"))
    for row in view["servers"]:
        notes = [t(f"cli.mcp.scope.{row['scope']}")]
        notes += [t("cli.mcp.off")] if not row["enabled"] else []
        notes += [t(f"cli.mcp.{row['approval']}")] if not row["active"] else []
        notes += [t("cli.mcp.shadowed")] if row["shadowed"] else []
        print(f"{row['name']}  ({', '.join(notes)})\n  {row['transport']}: {_target(row)}")
        if row["problem"]:
            print(f"  {row['problem']}")
    return 0


def _target(row: Mapping[str, Any]) -> str:
    return shlex.join([row.get("command", ""), *row.get("args", ())]) if row["transport"] == "stdio" else str(row.get("url", ""))


def _trust(args: argparse.Namespace, service: McpConfigService, _root: Path, _program: list[str]) -> int:
    rows = {row["name"]: row for row in service.describe()["servers"] if row["scope"] == "project"}
    names = args.name or [name for name, row in rows.items() if row["approval"] == "unasked"]
    if not names:
        print(t("cli.mcp.none_waiting"))
        return 0
    if missing := [name for name in names if name not in rows]:
        raise McpConfigError(t("cli.mcp.unknown", name=missing[0]))
    if not args.name and not args.all:
        # What it runs is what there is to decide on.
        print(t("cli.mcp.waiting"))
        for name in names:
            print(f"  {name}  {_target(rows[name])}")
        return 1
    for name in names:
        service.decide(name, True)
        print(t("cli.mcp.trusted", name=name, target=_target(rows[name])))
    return 0


def _distrust(args: argparse.Namespace, service: McpConfigService, _root: Path, _program: list[str]) -> int:
    for name in args.name:
        service.decide(name, False)
        print(t("cli.mcp.distrusted", name=name))
    return 0


def _find(service: McpConfigService, name: str, scope: str | None) -> str:
    """The scope the server is in: the one that was named, else the only one that has it."""
    scopes = [row["scope"] for row in service.describe()["servers"] if row["name"] == name and scope in (None, row["scope"])]
    if not scopes:
        raise McpConfigError(t("cli.mcp.unknown", name=name))
    if len(scopes) > 1:
        raise McpConfigError(t("cli.mcp.both_scopes", name=name))
    return str(scopes[0])


def _check(args: argparse.Namespace, service: McpConfigService, root: Path, _program: list[str]) -> int:
    if args.name:
        return _check_all([(_find(service, args.name, args.scope), args.name)], root)
    rows = [
        (row["scope"], row["name"]) for row in service.describe()["servers"]
        if row["enabled"] and row["active"] and not row["shadowed"] and args.scope in (None, row["scope"])
    ]
    if not rows:
        print(t("cli.mcp.none"))
    return _check_all(rows, root)


def _login(args: argparse.Namespace, service: McpConfigService, root: Path, _program: list[str]) -> int:
    print(t("cli.mcp.login"), file=sys.stderr)
    return _check_all([(_find(service, args.name, args.scope), args.name)], root, authenticate=True)


def _check_all(servers: list[tuple[str, str]], root: Path, *, authenticate: bool = False) -> int:
    if not servers:
        return 0
    # Keys may be in Wright's own .env.
    load_env()
    failed = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        checks = [
            (name, pool.submit(check_mcp_connection, root, scope, name, authenticate=authenticate)) for scope, name in servers
        ]
        for name, check in checks:
            result = check.result()
            print(f"{name}: {t('control.mcp.' + result['status'], count=result['tool_count'])}")
            if result["status"] != "connected":
                failed = 1
                advice = t("cli.mcp.sign_in", name=name) if result["status"] == "auth_required" else ""
                print("\n".join(f"  {line}" for line in (*str(result["error"]).splitlines(), *filter(None, [advice]))))
    return failed


def _switch(args: argparse.Namespace, service: McpConfigService, _root: Path, _program: list[str]) -> int:
    service.set_enabled(_find(service, args.name, args.scope), args.name, args.action == "enable")
    print(t(f"cli.mcp.{args.action}d", name=args.name))
    return 0


def _remove(args: argparse.Namespace, service: McpConfigService, _root: Path, _program: list[str]) -> int:
    service.remove(_find(service, args.name, args.scope), args.name)
    print(t("cli.mcp.removed", name=args.name))
    return 0


_ACTIONS: dict[str, Callable[[argparse.Namespace, McpConfigService, Path, list[str]], int]] = {
    "list": _list, "add": _add, "add-json": _add_json, "check": _check, "login": _login,
    "enable": _switch, "disable": _switch, "remove": _remove,
    "trust": _trust, "distrust": _distrust,
}

__all__ = ["run_mcp_command"]
