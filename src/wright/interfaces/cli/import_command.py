"""``wright import``: take over settings and conversations from Claude Code or Codex."""

from __future__ import annotations

import argparse
import json
import sys
from itertools import groupby
from pathlib import Path
from typing import Any

from ...application.composition.migration import migration
from ...application.migration.service import MigrationError
from ...core.true_paths import resolved
from ...domain.model.migration import ITEM_KINDS
from ..i18n import error_text, t

_SHOWN = 12


def run_import_command(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="wright import", description=t("cli.import.help"))
    parser.add_argument("tool", nargs="?", choices=("claude", "codex"), help=t("cli.import.help.tool"))
    parser.add_argument("--only", action="append", choices=ITEM_KINDS, metavar="KIND",
                        help=t("cli.import.help.only", kinds=", ".join(ITEM_KINDS)))
    parser.add_argument("--dry-run", action="store_true", help=t("cli.import.help.dry_run"))
    parser.add_argument("-y", "--yes", action="store_true", help=t("cli.import.help.yes"))
    parser.add_argument("--json", action="store_true", help=t("cli.plugin.help.json"))
    args = parser.parse_args(arguments)
    service = migration(resolved(Path.cwd()))
    tools = [args.tool] if args.tool else [tool["key"] for tool in service.tools()]
    if not tools:
        print(t("cli.import.no_tool"))
        return 1
    result = 0
    try:
        for tool in tools:
            result |= _one(service, tool, args)
    except (MigrationError, ValueError, OSError) as exc:
        print(error_text(exc), file=sys.stderr)
        return 1
    return result


def _one(service: Any, tool: str, args: argparse.Namespace) -> int:
    found = service.preview(tool)
    kinds = args.only or ITEM_KINDS
    found["items"] = [item for item in found["items"] if item["kind"] in kinds]
    fresh = [item for item in found["items"] if not item["present"]]
    if args.json and (args.dry_run or not fresh):
        print(json.dumps(found, ensure_ascii=False, indent=2))
        return 0
    if not args.json:
        _show(found, fresh)
    if args.dry_run or not fresh:
        return 0
    if not args.yes:
        if not sys.stdin.isatty():
            print(t("cli.import.say_yes"), file=sys.stderr)
            return 1
        if input(t("cli.import.ask", name=found["name"])).strip().lower() not in {"y", "yes"}:
            return 0
    done = service.take(tool, {item["id"] for item in fresh})
    if args.json:
        print(json.dumps(done, ensure_ascii=False, indent=2))
    else:
        print(t("cli.import.done", count=len(done["imported"]), name=found["name"]))
        for item in done["failed"]:
            print(t("cli.import.failed", what=item["title"], reason=item["error"]), file=sys.stderr)
    return 1 if done["failed"] else 0


def _show(found: dict[str, Any], fresh: list[dict[str, Any]]) -> None:
    print(t("cli.import.from", name=found["name"]))
    for kind, group in groupby(sorted(fresh, key=lambda item: ITEM_KINDS.index(item["kind"])), key=lambda item: item["kind"]):
        items = list(group)
        print(f"\n  {t(f'import.kind.{kind}')} ({len(items)})")
        for item in items[:_SHOWN]:
            print(f"    {_line(item)}"[:160])
        if len(items) > _SHOWN:
            print(f"    {t('cli.import.more', count=len(items) - _SHOWN)}")
    if not fresh:
        print(f"\n  {t('cli.import.nothing_new')}")
    elif present := len(found["items"]) - len(fresh):
        print(f"\n  {t('cli.import.present', count=present)}")
    if found["left_out"]:
        print(f"\n  {t('cli.import.left_out')}")
        for item in found["left_out"]:
            detail = f" ({item['detail']})" if item["detail"] else ""
            print(f"    {item['what'][:80]}: {t('import.left.' + item['reason'])}{detail}"[:240])
    print()


def _line(item: dict[str, Any]) -> str:
    if item["kind"] == "permissions":
        return f"{t('import.effect.' + item['detail'])}  {item['title']}"
    about = item["project"] or item["detail"]
    return f"{item['title']}  ·  {about}" if about else item["title"]


__all__ = ["run_import_command"]
