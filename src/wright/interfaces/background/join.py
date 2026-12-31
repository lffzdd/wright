"""Use the console that already runs in the background instead of starting another one."""

from __future__ import annotations

import argparse
import json
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from ...application.session.sharing import release_name
from ...application.workspace.catalog import WorkspaceCatalog
from ...core.background_hosts import HostRecord
from ...core.logger import get_logger
from ...core.workspace_registry import identity_for
from .resident import ResidentError, console, start, stop_host

logger = get_logger(__name__)

# What a console is started with. Asking for any of these means one of its own.
_OWN = {
    "transport": None, "hooks_config": None, "allow": [], "deny": [], "add_dir": [], "attach": [], "with_rag": False,
    "trust_project_mcp": False, "web_port": None, "web_capacity": 4, "mode": "coding",
}
# These belong to the session, so that a running console can open one with them.
_OF_SESSION = ("model", "environment", "permission_mode", "execution_mode")


def running_console(args: argparse.Namespace, project_root: Path) -> str:
    """The address of the page for this project and what was asked for; empty where a console has to be started."""
    # The desktop app always names a port, so that what the page keeps in the browser is found again.
    own = {name: value for name, value in _OWN.items() if name != "web_port" or not getattr(args, "desktop", False)}
    if any(getattr(args, name) != value for name, value in own.items()) or args.resume == "":
        return ""
    new = bool(args.task) and not args.resume and not args.continue_latest
    if not new and any(getattr(args, name) for name in _OF_SESSION):
        return ""
    host = _current(project_root)
    if host is None:
        return ""
    WorkspaceCatalog().open(project_root)
    if not (args.task or args.resume or args.continue_latest):
        return host.url
    try:
        return f"{host.url}&session={_open_session(host.url, args, project_root)}"
    except (OSError, ValueError, KeyError) as exc:
        logger.warning("the console in the background did not open the session: %s", exc)
        return ""


def _current(project_root: Path) -> HostRecord | None:
    host = console()
    if host is None or host.version == release_name() or host.working:
        return host
    if host.resident:
        try:
            return start(project_root)  # which replaces the older one
        except (ResidentError, OSError):
            return None
    stop_host(host)
    return None


def _open_session(url: str, args: argparse.Namespace, project_root: Path) -> str:
    place = urlsplit(url)
    origin = f"{place.scheme}://{place.netloc}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor())

    def post(path: str, body: dict[str, Any]) -> dict[str, Any]:
        request = urllib.request.Request(
            f"{origin}/api/v1{path}", json.dumps(body).encode(), {"Content-Type": "application/json", "Origin": origin},
        )
        with opener.open(request, timeout=60) as answer:
            return json.load(answer)

    post("/auth/exchange", {"token": place.fragment.removeprefix("bootstrap=")})
    asked = {"prompt": args.task, "resume": args.resume, "continue_latest": args.continue_latest, "command_id": uuid4().hex,
             **{name: getattr(args, name) for name in _OF_SESSION}}
    return str(post(f"/workspaces/{identity_for(project_root)}/sessions", {key: value for key, value in asked.items() if value})["session"]["session_id"])


__all__ = ["running_console"]
