"""``wright plugin``: install, list, update, switch and remove plugins."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from ...application.composition.plugins import PluginChange, PluginService
from ...domain.model.plugin import PluginError
from ..i18n import error_text, t


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="wright plugin", description=t("cli.plugin.help"))
    actions = parser.add_subparsers(dest="action", required=True, metavar="ACTION")
    listing = actions.add_parser("list", help=t("cli.plugin.help.list"))
    listing.add_argument("--json", action="store_true", help=t("cli.plugin.help.json"))
    install = actions.add_parser("install", help=t("cli.plugin.help.install"))
    install.add_argument("source", metavar="SOURCE", help=t("cli.plugin.help.source"))
    install.add_argument("name", metavar="NAME", nargs="?", default="", help=t("cli.plugin.help.name"))
    install.add_argument("--ref", default="", help=t("cli.plugin.help.ref"))
    update = actions.add_parser("update", help=t("cli.plugin.help.update"))
    update.add_argument("name", metavar="NAME", nargs="?", default="")
    for action in (install, update):
        action.add_argument("-y", "--yes", action="store_true", help=t("cli.plugin.help.yes"))
    for action in ("enable", "disable", "remove"):
        actions.add_parser(action, help=t(f"cli.plugin.help.{action}")).add_argument("name", metavar="NAME")
    return parser


def run_plugin_command(arguments: list[str]) -> int:
    args = _parser().parse_args(arguments)
    service = PluginService()
    try:
        if args.action == "list":
            rows = service.rows()
            print(json.dumps(rows, ensure_ascii=False, indent=2) if args.json else _listing(rows))
        elif args.action == "install":
            return _apply(service.prepare(args.source, args.name, args.ref), args.yes, "cli.plugin.installed")
        elif args.action == "update":
            return _update(service, args.name, args.yes)
        elif args.action == "remove":
            removed = service.remove(args.name)
            print(t("cli.plugin.removed", name=args.name))
            if removed["kept"]:
                print(t("cli.plugin.kept", path=removed["kept"]))
        else:
            service.set_enabled(args.name, args.action == "enable")
            print(t(f"cli.plugin.{args.action}d", name=args.name))
    except PluginError as exc:
        print(t("cli.plugin.failed", error=error_text(exc)), file=sys.stderr)
        return 1
    return 0


def _update(service: PluginService, name: str, yes: bool) -> int:
    rows = [row for row in service.rows() if (row["name"] == name if name else row["commit"])]
    if name and not rows:
        raise PluginError(f"no plugin {name!r} is installed")
    failed = 0
    for row in rows:
        try:
            change = service.prepare_update(row["name"])
        except PluginError as exc:
            # One repository that is gone does not keep the others from their updates.
            print(t("cli.plugin.failed", error=f"{row['name']}: {error_text(exc)}"), file=sys.stderr)
            failed = 1
            continue
        if change is None:
            print(t("cli.plugin.current", name=row["name"]))
        else:
            failed = _apply(change, yes, "cli.plugin.updated") or failed
    return failed


def _apply(change: PluginChange, yes: bool, done: str) -> int:
    try:
        print(_describe(change.view))
        if change.new_programs and not yes and not _agreed(change.new_programs):
            print(t("cli.plugin.not_changed"), file=sys.stderr)
            change.cancel()
            return 1
        change.apply()
    except BaseException:
        change.cancel()
        raise
    print(t(done, name=change.view["name"]))
    return 0


def _agreed(programs: tuple[str, ...]) -> bool:
    print("\n" + t("cli.plugin.programs"))
    for line in programs:
        print(f"  {line}")
    if not sys.stdin.isatty():
        print(t("cli.plugin.needs_yes"), file=sys.stderr)
        return False
    try:
        return input(t("cli.plugin.agree")).strip().lower() in {"y", "yes"}
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def _describe(row: dict[str, Any]) -> str:
    title = " ".join(filter(None, (row["name"], row["version"], row["commit"][:8] and f"({row['commit'][:8]})")))
    lines = [title if row["enabled"] else f"{title}  {t('cli.plugin.off')}"]
    if row["description"]:
        lines.append(f"  {row['description']}")
    if row["skills"]:
        lines.append(f"  {t('cli.plugin.skills')}: {', '.join('/' + name for name in row['skills'])}")
    if row["agents"]:
        lines.append(f"  {t('cli.plugin.agents')}: {', '.join(row['agents'])}")
    if row["mcp_servers"]:
        lines.append(f"  {t('cli.plugin.servers')}: {', '.join(row['mcp_servers'])}")
    if row["language_servers"]:
        lines.append(f"  {t('cli.plugin.language_servers')}: {', '.join(row['language_servers'])}")
    if hooks := sum(line.startswith("hook ") for line in row["programs"]):
        lines.append(f"  {t('cli.plugin.hooks')}: {hooks}")
    lines.extend(f"  {t('cli.plugin.unsupported_hook')}: {reason}" for reason in row["unsupported_hooks"])
    lines.extend(f"  {t('cli.plugin.unused', reason=problem)}" for problem in row["problems"])
    return "\n".join(lines)


def _listing(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return t("cli.plugin.none")
    return "\n\n".join(f"{_describe(row)}\n  {t('cli.plugin.from', source=row['source'])}" for row in rows)


__all__ = ["run_plugin_command"]
