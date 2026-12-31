"""``wright open``: the page of a console that already runs, signed in."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
import webbrowser

from ..i18n import t
from ..web.auth import BootstrapAuth, web_secret
from ..web.ports import USUAL_PORTS

_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def run_open_command(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="wright open", description=t("cli.open.help"))
    parser.add_argument("port", nargs="?", type=int, help=t("cli.open.port"))
    parser.add_argument("--no-open", action="store_true", help=t("cli.help.no_open"))
    given = parser.parse_args(arguments)
    auth = BootstrapAuth(secret=web_secret())
    strange = 0
    for port in [given.port] if given.port else USUAL_PORTS:
        origin = f"http://127.0.0.1:{port}"
        if not _is_console(origin):
            continue
        if not _knows(origin, auth.login_token()):
            strange = strange or port
            continue
        url = f"{origin}/#bootstrap={auth.login_token()}"
        print(f"Wright Web: {url}")
        if not given.no_open:
            webbrowser.open(url)
        return 0
    print(t("cli.open.strange", port=strange) if strange else t("cli.open.none"), file=sys.stderr)
    return 1


def _is_console(origin: str) -> bool:
    try:
        with _DIRECT.open(f"{origin}/api/v1/health", timeout=3) as answer:
            return json.load(answer).get("service") == "wright-web"
    except (OSError, ValueError, AttributeError):
        return False


def _knows(origin: str, token: str) -> bool:
    """One with another data folder signs with another secret, and an older version with none."""
    request = urllib.request.Request(
        f"{origin}/api/v1/auth/exchange", json.dumps({"token": token}).encode(),
        {"Content-Type": "application/json", "Origin": origin},
    )
    try:
        with _DIRECT.open(request, timeout=3):
            return True
    except OSError:
        return False


__all__ = ["run_open_command"]
