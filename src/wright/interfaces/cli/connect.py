"""``wright connect HOST``: the web console of a server in the browser of this computer, through SSH.

Nothing on the server is opened to the network. SSH says who may come in, as it does for a shell.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import webbrowser
from collections.abc import Iterator
from urllib.parse import urlsplit, urlunsplit

from ..i18n import t

# A command over SSH reads fewer startup files than a shell does, so the usual place of uv's programs is added.
_START = (
    """sh -lc 'PATH="$PATH:$HOME/.local/bin"; command -v wright >/dev/null 2>&1 || exit 127; """
    """exec wright background start --json'"""
)
_MISSING, _NO_SSH, _USAGE = 127, 255, 2
_WAITS = (1, 2, 5, 10, 30)
_OPEN_SECONDS = 20


class ConnectError(RuntimeError):
    """The text is for the person."""


class _Dropped(ConnectError):
    """SSH itself failed. Worth another try when it worked before."""


@contextlib.contextmanager
def _one_sign_in(host: str) -> Iterator[list[str]]:
    """Options with which later connections use the first one, so a password is asked for once."""
    if os.name == "nt":  # its OpenSSH cannot share a connection
        yield []
        return
    # Short, because the path of a socket may have about 100 characters.
    with tempfile.TemporaryDirectory(prefix="wr-", dir="/tmp") as folder:
        control = f"{folder}/s"
        try:
            yield ["-o", "ControlMaster=auto", "-o", f"ControlPath={control}", "-o", "ControlPersist=60"]
        finally:
            subprocess.run(["ssh", "-o", f"ControlPath={control}", "-O", "exit", "--", host],
                           stdin=subprocess.DEVNULL, capture_output=True, check=False)


def _console_of(host: str, shared: list[str]) -> str:
    """The address of the console there, with the token that signs in. It is started if it does not run."""
    try:
        done = subprocess.run(["ssh", "-T", *shared, "--", host, _START], stdout=subprocess.PIPE, text=True, check=False)
    except FileNotFoundError as exc:
        raise ConnectError(t("cli.connect.no_ssh")) from exc
    if done.returncode == _NO_SSH:
        raise _Dropped(t("cli.connect.unreachable", host=host))
    if done.returncode == _MISSING:
        raise ConnectError(t("cli.connect.not_installed", host=host))
    if done.returncode == _USAGE:
        raise ConnectError(t("cli.connect.too_old", host=host))
    for line in reversed(done.stdout.splitlines()):  # startup files may print something as well
        with contextlib.suppress(ValueError, KeyError, TypeError):
            return str(json.loads(line)["url"])
    raise ConnectError(t("cli.connect.not_started", host=host))


def _free_port(wanted: int) -> int:
    with socket.socket() as probe:
        if os.name != "nt":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", wanted))
        except OSError as exc:
            raise ConnectError(t("cli.connect.port_taken", port=wanted)) from exc
        return int(probe.getsockname()[1])


def _forward(host: str, shared: list[str], here: int, there: int) -> subprocess.Popen:
    """The tunnel, once it takes connections."""
    tunnel = subprocess.Popen(
        ["ssh", "-N", "-T", *shared, "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=15",
         "-o", "ServerAliveCountMax=3", "-L", f"127.0.0.1:{here}:127.0.0.1:{there}", "--", host],
    )
    until = time.monotonic() + _OPEN_SECONDS
    # Without a shared connection the person may still have to type a password, for as long as it takes.
    while tunnel.poll() is None and (not shared or time.monotonic() < until):
        with contextlib.suppress(OSError):
            socket.create_connection(("127.0.0.1", here), timeout=1).close()
            return tunnel
        time.sleep(0.1)
    _end(tunnel)
    raise _Dropped(t("cli.connect.unreachable", host=host))


def _end(tunnel: subprocess.Popen) -> None:
    if tunnel.poll() is None:
        tunnel.terminate()
        try:
            tunnel.wait(5)
        except subprocess.TimeoutExpired:
            tunnel.kill()
            tunnel.wait()


def _stay_connected(host: str, shared: list[str], port: int, opens: bool) -> None:
    shown, failures = "", 0
    while True:
        try:
            there = urlsplit(_console_of(host, shared))
            port = port or _free_port(0)
            tunnel = _forward(host, shared, port, int(there.port or 0))
        except _Dropped:
            if not shown:
                raise
            time.sleep(_WAITS[min(failures, len(_WAITS) - 1)])
            failures += 1
            continue
        try:
            failures = 0
            address = urlunsplit(there._replace(netloc=f"127.0.0.1:{port}"))
            if address == shown:
                print(t("cli.connect.back"), flush=True)
            else:  # the first time, or the console there has started anew and wants a new sign-in
                print(t("cli.connect.open", host=host, url=address), flush=True)
                if opens:
                    webbrowser.open(address)
            shown = address
            tunnel.wait()
        finally:
            _end(tunnel)
        print(t("cli.connect.lost"), file=sys.stderr, flush=True)


def run_connect_command(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="wright connect", description=t("cli.connect.help"))
    parser.add_argument("host", metavar="[USER@]HOST", help=t("cli.connect.help.host"))
    parser.add_argument("--port", type=int, default=0, help=t("cli.connect.help.port"))
    parser.add_argument("--no-open", action="store_true", help=t("cli.help.no_open"))
    given = parser.parse_args(arguments)
    try:
        port = _free_port(given.port) if given.port else 0
        with _one_sign_in(given.host) as shared:
            _stay_connected(given.host, shared, port, not given.no_open)
    except ConnectError as exc:
        print(exc, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n" + t("cli.connect.closed", host=given.host))
    return 0


__all__ = ["run_connect_command"]
