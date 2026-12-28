"""``wright browser``: let the agent use the browser the user works in, on the websites they allow."""

from __future__ import annotations

import argparse
import sys
from typing import Any

from ...application.composition.user_browser import UserBrowserSetup
from ..i18n import t


def run_browser_command(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="wright browser", description=t("cli.browser.help"))
    actions = parser.add_subparsers(dest="action", metavar="ACTION")
    for name in ("setup", "remove"):
        actions.add_parser(name, help=t(f"cli.browser.help.{name}"))
    action = parser.parse_args(arguments).action
    setup = UserBrowserSetup()
    try:
        view = setup.install() if action == "setup" else setup.remove() if action == "remove" else setup.view()
    except OSError as exc:
        print(t("cli.hooks.not_saved", error=exc), file=sys.stderr)
        return 1
    print(t("cli.browser.removed") if action == "remove" else _state(view))
    return 0


def _state(view: dict[str, Any]) -> str:
    if not view["available"]:
        return t("cli.browser.unavailable")
    if view["connected"]:
        text = t("cli.browser.connected", names=", ".join(view["connected"]))
    elif view["browsers"]:
        text = t("cli.browser.steps", names=", ".join(view["browsers"]), folder=view["folder"])
    else:
        text = t("cli.browser.not_set_up")
    return f"{text}\n{t('cli.browser.support', hint=view['support'])}" if view["support"] else text


__all__ = ["run_browser_command"]
