"""What one conversation's browser may reach, and what its pages answered.

Pages on ports that this conversation's own commands serve are open to the
agent. A page of another program on this computer needs the user's approval,
which holds while that page's origin is the one in front. Everything else is
refused at the proxy, whatever a page or a script tries: other local services
and every address outside this computer.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from ...domain.gateway.browser import BrowserEngineFactory, BrowserError
from ...domain.policy.permission.hosts import format_authority, normalize_host

_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})
_OPEN_SECONDS, _SECONDS = 90.0, 45.0
_MAX_BLOCKED = 20


def local_origin(url: str) -> tuple[str, int]:
    """Host and port of a page on this computer; raises ``ValueError`` for every other address."""
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("url must start with http:// or https://")
    if parts.username or parts.password:
        raise ValueError("url must not contain a user name or password")
    host = normalize_host(parts.hostname)
    if host is None or not (host in _LOOPBACK or host.endswith(".localhost")):
        raise ValueError(
            f"The browser opens pages on this computer only, such as http://localhost:5173, not {parts.hostname}. "
            "Use web_fetch to read a public page."
        )
    return host, parts.port or (443 if parts.scheme == "https" else 80)


class BrowserSession:
    """The decider of its own browser's proxy, and the operations the browser tools call."""

    def __init__(self, engine_factory: BrowserEngineFactory, served_ports: Callable[[], frozenset[int]]) -> None:
        self._served_ports = served_ports
        self._engine = engine_factory(self)
        self._lock = threading.Lock()
        self._approved: tuple[str, int] | None = None
        self._refused: set[str] = set()
        self._closed = False

    # Decisions -------------------------------------------------------------

    def reaches_freely(self, url: str) -> bool:
        """Whether opening ``url`` needs no question; raises ``ValueError`` when it is never opened."""
        origin = local_origin(url)
        return origin[1] in self._served_ports() or origin == self._approved

    def decide(self, host: str, port: int, *, private: bool) -> bool:
        if self.still_allowed(host, port, private=private):
            return True
        with self._lock:
            self._refused.add(format_authority(host, port))
        return False

    def still_allowed(self, host: str, port: int, *, private: bool) -> bool:
        name = normalize_host(host)
        if self._closed or name is None or not (name in _LOOPBACK or name.endswith(".localhost")):
            return False
        return port in self._served_ports() or (name, port) == self._approved

    # Operations ------------------------------------------------------------

    def open(self, url: str, *, width: int, height: int, cancelled: Callable[[], bool]) -> dict[str, Any]:
        origin = local_origin(url)
        # The call was authorized before it came here, so this origin is allowed now.
        # A port of our own is not kept: when its command ends, so does the permission.
        self._approved = None if origin[1] in self._served_ports() else origin
        return self._request("open", {"url": url, "width": width, "height": height}, cancelled, _OPEN_SECONDS)

    def request(self, operation: str, arguments: dict[str, Any], *, cancelled: Callable[[], bool]) -> dict[str, Any]:
        return self._request(operation, arguments, cancelled, _SECONDS)

    def close(self) -> None:
        self._closed = True
        self._engine.close()

    def _request(
        self, operation: str, arguments: dict[str, Any], cancelled: Callable[[], bool], timeout: float,
    ) -> dict[str, Any]:
        if self._closed:
            raise BrowserError("The browser of this conversation is closed")
        with self._lock:
            self._refused.clear()
        answer = self._engine.request(operation, arguments, timeout=timeout, cancelled=cancelled)
        requested = {_authority(url) for url in answer.pop("requested")}
        with self._lock:
            # The browser asks for addresses of its own accord too; only the page's are worth a word.
            blocked = sorted(self._refused & requested)[:_MAX_BLOCKED]
        if blocked:
            answer["blocked"] = blocked
            # The same failures in the browser's words say less.
            answer["news"] = [line for line in answer["news"] if not any(_mentions(line, item) for item in blocked)]
        return answer


def _authority(url: str) -> str:
    try:
        parts = urlsplit(url)
        port = parts.port or {"https": 443, "wss": 443}.get(parts.scheme, 80)
        return format_authority(normalize_host(parts.hostname or "") or "", port)
    except ValueError:
        return ""


def _mentions(line: str, authority: str) -> bool:
    return any(_authority(word.strip("(),'\"")) == authority for word in line.split() if "://" in word)


__all__ = ["BrowserSession", "local_origin"]
