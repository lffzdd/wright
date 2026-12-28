"""``wright update``: install a newer Wright, a certain version, or the one before."""

from __future__ import annotations

import argparse
import sys

from ...application.composition.updates import updates
from ...application.settings.releases import ReleaseCheckError
from ...application.settings.updates import UpdateError
from ...domain.gateway.installer import InstallError
from ..background.resident import resident
from ..i18n import error_text, t


def run_update_command(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="wright update", description=t("cli.update.help"))
    parser.add_argument("version", nargs="?", default="", metavar="VERSION", help=t("cli.update.help.version"))
    what = parser.add_mutually_exclusive_group()
    what.add_argument("--check", action="store_true", help=t("cli.update.help.check"))
    what.add_argument("--back", action="store_true", help=t("cli.update.help.back"))
    args = parser.parse_args(arguments)
    if args.version and (args.check or args.back):
        parser.error(t("cli.update.one_of"))
    try:
        if args.check:
            return _check()
        print(t("cli.update.installing"), file=sys.stderr)
        version = updates().back() if args.back else updates().update(args.version)
    except (UpdateError, InstallError, ReleaseCheckError, OSError) as exc:
        print(error_text(exc), file=sys.stderr)
        return 1
    if not version:
        print(t("cli.update.current"))
        return 0
    print(t("cli.update.done", version=version))
    if resident() is not None:
        print(t("cli.update.background"))
    return 0


def _check() -> int:
    found = updates().check()
    if not found["latest"]:
        print(t("cli.update.none", current=found["current"]))
    elif not found["available"]:
        print(t("cli.update.newest", current=found["current"]))
    else:
        print(t("cli.update.available", version=found["latest"], current=found["current"]))
        if found["notes"]:
            print(f"\n{found['notes'].strip()}\n")
        print(found["url"])
    return 0


__all__ = ["run_update_command"]
