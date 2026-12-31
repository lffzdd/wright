"""Where the console listens: the same address each time, so that a bookmark and an open tab stay good."""

from __future__ import annotations

import socket
import sys

# The first is the usual one; the others are for more consoles at the same time.
USUAL_PORTS = range(9744, 9754)


def listen(port: int | None) -> socket.socket:
    """A socket that accepts connections from now on. None takes a usual port, 0 any free one.

    The URL is printed and opened before uvicorn has started. Browsers that
    connect in between wait in the backlog instead of being refused.
    """
    if port is None:
        for usual in USUAL_PORTS:
            try:
                return _bound(usual)
            except OSError:
                continue
        port = 0
    try:
        return _bound(port)
    except OSError as exc:
        raise SystemExit(f"cannot listen on 127.0.0.1:{port}: {exc.strerror or exc}") from exc


def _bound(port: int) -> socket.socket:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if sys.platform != "win32":
            # On Windows this option would let two processes share the port.
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", port))
        listener.listen(128)
    except OSError:
        listener.close()
        raise
    return listener


__all__ = ["USUAL_PORTS", "listen"]
