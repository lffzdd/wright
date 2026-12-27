"""``wright knowledge``: the documents that Wright searches."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from textwrap import shorten
from typing import Any

from ...application.composition.settings import knowledge_library
from ...domain.model.knowledge import KnowledgeError
from ...domain.model.settings import SettingsError
from ..i18n import error_text, t


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="wright knowledge", description=t("cli.knowledge.help"))
    actions = parser.add_subparsers(dest="action", required=True, metavar="ACTION")
    actions.add_parser("list", help=t("cli.knowledge.help.list"))
    add = actions.add_parser("add", help=t("cli.knowledge.help.add"))
    add.add_argument("source", metavar="SOURCE", help=t("cli.knowledge.help.source"))
    remove = actions.add_parser("remove", help=t("cli.knowledge.help.remove"))
    remove.add_argument("source", metavar="SOURCE", help=t("cli.knowledge.help.name"))
    for action in (add, remove):
        action.add_argument("--all-projects", action="store_true", help=t("cli.knowledge.help.all_projects"))
    actions.add_parser("search", help=t("cli.knowledge.help.search")).add_argument("words", metavar="WORD", nargs="+")
    return parser


def run_knowledge_command(arguments: list[str]) -> int:
    args = _parser().parse_args(arguments)
    try:
        library = knowledge_library(Path.cwd())
        if args.action == "add":
            if args.source.startswith(("http://", "https://")):
                library.add_page(args.source, args.all_projects)
            else:
                library.add_path(args.source, args.all_projects)
        elif args.action == "remove":
            library.remove(library.find(args.source, args.all_projects), args.all_projects)
        elif args.action == "search":
            print(_hits(library.search(" ".join(args.words))))
            return 0
        library.refresh()
        status = library.status()
    except (KnowledgeError, SettingsError) as exc:
        print(t("cli.knowledge.failed", error=error_text(exc)), file=sys.stderr)
        return 1
    print(_listing(status))
    if not status["enabled"]:
        print(t("cli.knowledge.off"))
    return 0


def _listing(status: dict[str, Any]) -> str:
    lines = []
    for where in ("project", "everywhere"):
        rows = status[where]["sources"]
        lines.append(t(f"cli.knowledge.{where}"))
        lines += [f"  {row['name']}  {_state(row)}" for row in rows] or [f"  {t('cli.knowledge.none')}"]
    return "\n".join(lines)


def _state(row: dict[str, Any]) -> str:
    if row["reason"]:
        return t(f"cli.knowledge.reason.{row['reason']}")
    ready = t("cli.knowledge.ready", count=row["documents"])
    return f"{ready} {t('cli.knowledge.skipped', count=row['skipped_count'])}" if row["skipped_count"] else ready


def _hits(found: dict[str, Any]) -> str:
    lines = [found["note"]] if found["note"] else []
    for hit in found["hits"]:
        place = f":{hit['line']}" if hit["line"] else ""
        if hit.get("page"):
            place = f"  {t('cli.knowledge.page', page=hit['page'])}"
        lines.append(f"{hit['source']}{place}\n  {shorten(hit['content'], 200, placeholder='…')}")
    return "\n".join(lines) or t("cli.knowledge.no_hits")
