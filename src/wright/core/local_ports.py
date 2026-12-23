"""Who listens on this computer's own ports."""

from __future__ import annotations

import socket
import subprocess
import sys

LOOPBACK = ("127.0.0.1", "::1")


def _connect(address: str, port: int, timeout: float) -> socket.socket | None:
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((address, port))
        return sock
    except OSError:
        sock.close()
        return None


def port_in_use(port: int) -> bool:
    for address in LOOPBACK:
        sock = _connect(address, port, 0.5)
        if sock is not None:
            sock.close()
            return True
    return False


def port_serves(port: int) -> bool:
    """Whether a program answers on ``port``.

    A relay accepts before the program behind it listens and then hangs up, so a
    connection that ends at once does not count.
    """
    for address in LOOPBACK:
        sock = _connect(address, port, 0.5)
        if sock is None:
            continue
        with sock:
            sock.settimeout(0.2)
            try:
                if sock.recv(1):
                    return True
            except TimeoutError:
                return True
            except OSError:
                pass
    return False


def port_open_to_network(port: int) -> bool:
    """Whether a program listens on ``port`` for more than this computer itself (macOS).

    Asked of the system rather than tried: with a VPN or proxy app, this computer's own
    address can accept connections nobody listens for.
    """
    if sys.platform != "darwin":
        return False
    try:
        listed = subprocess.run(
            ["/usr/sbin/lsof", "-nP", f"-iTCP:{int(port)}", "-sTCP:LISTEN", "-Fn"],
            capture_output=True, text=True, timeout=5, check=False,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    names = [line[1:] for line in listed.splitlines() if line.startswith("n")]
    return any(not name.startswith(("127.", "[::1]")) for name in names)


def listen_on_loopback(port: int) -> socket.socket:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", port))
        listener.listen(128)
        return listener
    except BaseException:
        listener.close()
        raise
