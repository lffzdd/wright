"""``wright worktrees``: what a new worktree of this project gets, and whether its commands may run."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ...application.composition.stores import worktree_setup
from ...core.true_paths import resolved
from ..commands import worktree_setup_text
from ..i18n import t


def run_worktrees_command(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="wright worktrees", description=t("cli.worktrees.help"))
    actions = parser.add_subparsers(dest="action", metavar="ACTION")
    for name in ("trust", "distrust"):
        actions.add_parser(name, help=t(f"cli.worktrees.help.{name}"))
    action = parser.parse_args(arguments).action
    setup = worktree_setup(resolved(Path.cwd()))
    if action and setup.status != "none":
        try:
            setup.decide(action == "trust")
        except OSError as exc:
            print(t("cli.hooks.not_saved", error=exc), file=sys.stderr)
            return 1
    print(worktree_setup_text(setup.view()))
    return 0


__all__ = ["run_worktrees_command"]
