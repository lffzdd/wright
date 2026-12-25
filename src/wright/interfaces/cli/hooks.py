"""``wright hooks``: look at the hooks a project brings along, and approve or refuse them."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ...application.composition.settings import project_hooks
from ...core.true_paths import resolved
from ..commands import project_hooks_text
from ..i18n import t


def run_hooks_command(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="wright hooks", description=t("cli.hooks.help"))
    actions = parser.add_subparsers(dest="action", metavar="ACTION")
    for name in ("trust", "distrust"):
        actions.add_parser(name, help=t(f"cli.hooks.help.{name}"))
    action = parser.parse_args(arguments).action
    hooks = project_hooks(resolved(Path.cwd()))
    if action and hooks.status != "none":
        try:
            hooks.decide(action == "trust")
        except OSError as exc:
            print(t("cli.hooks.not_saved", error=exc), file=sys.stderr)
            return 1
    print(project_hooks_text(hooks.view(), commands="wright hooks"))
    return 0


__all__ = ["run_hooks_command"]
