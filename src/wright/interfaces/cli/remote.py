"""``wright remote``: reach this computer from a phone. ``wright relay``: the server in between."""

from __future__ import annotations

import argparse
import os
import socket
import sys
import time
from datetime import datetime
from pathlib import Path

from ...application.composition.remote import RemoteAccess, RemoteError
from ...domain.model.settings import SettingsError
from ..background.resident import ResidentError, start, supported
from ..i18n import error_text, t
from ..qr import qr_text

_CONNECT_SECONDS = 20.0
PASSWORD = "WRIGHT_RELAY_PASSWORD"


def run_remote_command(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="wright remote", description=t("cli.remote.help"))
    actions = parser.add_subparsers(dest="action", metavar="ACTION")
    actions.add_parser("status", help=t("cli.remote.help.status"))
    on = actions.add_parser("on", help=t("cli.remote.help.on"), epilog=t("cli.remote.help.password", name=PASSWORD))
    on.add_argument("relay", nargs="?", metavar="ADDRESS")
    actions.add_parser("off", help=t("cli.remote.help.off"))
    actions.add_parser("pair", help=t("cli.remote.help.pair"))
    actions.add_parser("remove", help=t("cli.remote.help.remove")).add_argument("device", metavar="PHONE")
    given = parser.parse_args(arguments)
    access = RemoteAccess()
    try:
        if given.action == "on":
            access.change(enabled=True, relay=given.relay, password=os.environ.get(PASSWORD))
            return _serve(access)
        if given.action == "off":
            access.change(enabled=False)
        elif given.action == "pair":
            return _serve(access) or _pair(access)
        elif given.action == "remove":
            return _remove(access, given.device)
        return _status(access)
    except (RemoteError, SettingsError, ResidentError, OSError) as exc:
        print(error_text(exc), file=sys.stderr)
        return 1


def _serve(access: RemoteAccess) -> int:
    """Have a console running, and wait until it has reached the relay."""
    view = access.view()
    if not view["enabled"] or not view["relay"]:
        print(t("cli.remote.off_hint"), file=sys.stderr)
        return 1
    if supported():
        start()
    until = time.monotonic() + _CONNECT_SECONDS
    while (view := access.view())["state"] != "connected" and time.monotonic() < until:
        if view["state"] == "failed":
            break
        time.sleep(0.3)
    _status(access)
    return 0 if view["state"] == "connected" else 1


def _status(access: RemoteAccess) -> int:
    view = access.view()
    print(t(f"cli.remote.state.{view['state']}", relay=view["relay"], problem=view["problem"]))
    for device in view["devices"]:
        seen = datetime.fromtimestamp(device["seen_at"]).strftime("%Y-%m-%d %H:%M")
        print(f"  {device['id'][:8]}  {device['name']}  {t('cli.remote.seen', at=seen)}")
    if not view["devices"]:
        print(t("cli.remote.no_phones"))
    return 0


def _pair(access: RemoteAccess) -> int:
    invitation = access.invite()
    known = {device["id"] for device in access.view()["devices"]}
    print(f"\n{qr_text(invitation['url'])}\n\n{invitation['url']}\n\n{t('cli.remote.scan')}", flush=True)
    try:
        while time.time() < invitation["expires_at"]:
            time.sleep(0.5)
            added = [device for device in access.view()["devices"] if device["id"] not in known]
            if added:
                print(t("cli.remote.paired", name=added[0]["name"]))
                return 0
    except KeyboardInterrupt:
        return 130
    print(t("cli.remote.expired"), file=sys.stderr)
    return 1


def _remove(access: RemoteAccess, name: str) -> int:
    alike = [item for item in access.view()["devices"] if item["id"].startswith(name) or item["name"] == name]
    if len(alike) != 1:
        print(t("cli.remote.unknown", name=name), file=sys.stderr)
        return 1
    access.remove(alike[0]["id"])
    print(t("cli.remote.removed", name=alike[0]["name"]))
    return 0


def run_relay_command(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="wright relay", description=t("cli.relay.help"), epilog=t("cli.relay.help.password", name=PASSWORD))
    parser.add_argument("--host", default="127.0.0.1", help=t("cli.relay.help.host"))
    parser.add_argument("--port", type=int, default=8790)
    given = parser.parse_args(arguments)

    import uvicorn

    from ..relay.server import create_relay

    static = Path(__file__).resolve().parents[1] / "web" / "static"
    password = os.environ.get(PASSWORD, "")
    if not password:
        print(t("cli.relay.open"), file=sys.stderr)
    class Relay(uvicorn.Server):
        async def startup(self, sockets: list[socket.socket] | None = None) -> None:
            await super().startup(sockets)
            if self.started:  # said once it is true: whoever waits for the line connects at once
                print(t("cli.relay.listening", host=given.host, port=given.port), flush=True)

    server = Relay(uvicorn.Config(
        create_relay(static, password=password), host=given.host, port=given.port, log_level="warning",
        # Behind a proxy that takes care of https the browser's address differs from ours.
        proxy_headers=False, ws_max_size=65535, ws_ping_interval=20, ws_ping_timeout=20,
    ))
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    return 0 if server.started else 1


__all__ = ["run_relay_command", "run_remote_command"]
