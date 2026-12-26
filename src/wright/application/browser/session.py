"""What one conversation's browser may reach, and what its pages answered.

A page is either one of this computer or a website, and the browser never holds
both: going from one to the other starts it afresh, so that no website meets a
program of the user's or what a local page left behind.

- Pages on ports that this conversation's own commands serve are open to the
  agent. A page of another program on this computer needs the user's approval.
  Outside this computer they reach the usual hosts of fonts, libraries and
  sample pictures (``page_assets``), and hosts the user allowed by a rule.
- A file of the project is a page too, served to this browser only (``PageFiles``).
- A website needs approval as well. Its pages load what they want from public
  addresses, and nothing from this computer or its network.

An approval holds while that origin or website is the one in front. When a page
leads elsewhere, the agent learns the address and not the content. The proxy
applies these limits, whatever a page or a script tries.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from ...core.local_ports import port_in_use
from ...domain.gateway.browser import BrowserEngineFactory, BrowserError, PageFiles
from ...domain.policy.permission.hosts import (
    format_authority,
    is_private_literal,
    normalize_host,
)
from ...domain.policy.permission.page_assets import is_page_asset_host

_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})
_OPEN_SECONDS, _SECONDS = 90.0, 45.0
_MAX_BLOCKED = 20

Origin = tuple[str, int]
# What the user's rules say about a host: "allow", "deny", "ask" or, without a rule, nothing.
HostRules = Callable[[str, int, bool], str]


def page_origin(url: str) -> Origin:
    """Host and port of a page; raises ``ValueError`` for what the browser never opens."""
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("url must start with http:// or https://, or be the path of a file that exists")
    if parts.username or parts.password:
        raise ValueError("url must not contain a user name or password")
    host = normalize_host(parts.hostname)
    if host is None:
        raise ValueError(f"{parts.hostname} is not a host name or address")
    return host, parts.port or (443 if parts.scheme == "https" else 80)


def _on_this_computer(host: str) -> bool:
    return host in _LOOPBACK or host.endswith(".localhost")


def _site(origin: Origin) -> Origin:
    """A website sends its visitors on to https and to or from ``www``; that is still the same one."""
    host, port = origin
    return host.removeprefix("www."), 443 if port == 80 else port


class BrowserSession:
    """The decider of its own browser's proxy, and the operations the browser tools call."""

    def __init__(
        self, engine_factory: BrowserEngineFactory, served_ports: Callable[[], frozenset[int]],
        rules: HostRules = lambda _host, _port, _private: "",
        answers: Callable[[int], bool] = port_in_use,
        files: PageFiles | None = None,
    ) -> None:
        self._files = files
        self._answers = answers
        self._served_ports = served_ports
        self._rules = rules
        self._engine = engine_factory(self)
        self._lock = threading.Lock()
        self._approved: Origin | None = None
        # Which of the two kinds of page the browser holds; None while it changes.
        self._web: bool | None = None
        self._front = ""
        self._refused: set[str] = set()
        self._closed = False

    # Decisions -------------------------------------------------------------

    def reaches_freely(self, url: str) -> bool:
        """Whether opening ``url`` needs no question; raises ``ValueError`` when it cannot be opened."""
        if self._files is not None and self._files.find(url) is not None:
            return True
        origin = page_origin(url)
        if _on_this_computer(origin[0]):
            if self._is_own(origin[1]) or origin == self._approved:
                return True
            # Without a program there, nobody can say whether to trust it. The usual reason
            # is a server of the agent's own that has ended.
            if not self._answers(origin[1]):
                raise ValueError(
                    f"Nothing answers at {format_authority(*origin)}: no server is running there. "
                    "Start it with the shell tool in the background, naming its port in ports, then open the page"
                )
            return False
        return self._is_approved_site(origin)

    def website(self) -> str:
        """The address of the page in front when it is not one of this computer."""
        origin = _origin_of(self._front)
        return self._front if origin is not None and not _on_this_computer(origin[0]) else ""

    def decide(self, host: str, port: int, *, private: bool) -> bool:
        if self.still_allowed(host, port, private=private):
            return True
        with self._lock:
            self._refused.add(format_authority(host, port))
        return False

    def still_allowed(self, host: str, port: int, *, private: bool) -> bool:
        name = normalize_host(host)
        if self._closed or name is None or self._web is None:
            return False
        rule = self._rules(name, port, private)
        if rule == "deny":
            return False
        if _on_this_computer(name):
            return not self._web and (self._is_own(port) or (name, port) == self._approved)
        if not self._web and not private and not rule and is_page_asset_host(name, port):
            return True
        if not self._web or (private and not is_private_literal(name)):
            # A public name that leads into the user's network needs a rule that says so.
            return rule == "allow"
        return not private or rule == "allow" or (name, port) == self._approved

    def _is_own(self, port: int) -> bool:
        """Whether this conversation serves the port: one of its commands, or its files."""
        return port in self._served_ports() or (self._files is not None and port == self._files.port)

    def _is_approved_site(self, origin: Origin) -> bool:
        return self._web is True and self._approved is not None and _site(origin) == _site(self._approved)

    # Operations ------------------------------------------------------------

    def open(self, url: str, *, width: int, height: int, cancelled: Callable[[], bool]) -> dict[str, Any]:
        file = self._files.find(url) if self._files is not None else None
        if self._files is not None and file is not None:
            try:
                url = self._files.address(file)
            except OSError as exc:
                raise BrowserError(f"{file} cannot be shown: {exc}") from exc
        origin = page_origin(url)
        web = not _on_this_computer(origin[0])
        if web is not self._web:
            # Until the old pages are gone, neither set of limits may hold for them.
            self._web, self._approved, self._front = None, None, ""
            if self._engine.running:
                self._engine.request("reset", {}, timeout=_SECONDS, cancelled=cancelled)
        # The page in front led here and was held back until now. Loading it again could lose what it shows.
        waiting = web and url == self._front and not self._is_approved_site(origin)
        # The call was authorized before it came here, so this origin is allowed now.
        # A port of our own is not kept: when its command ends, so does the permission.
        self._approved = None if not web and self._is_own(origin[1]) else origin
        self._web = web
        if waiting:
            return self._request("view", {}, cancelled, _SECONDS)
        # Servers on this computer often use a certificate they made themselves.
        arguments = {"url": url, "width": width, "height": height, "any_certificate": not web}
        answer = self._request("open", arguments, cancelled, _OPEN_SECONDS)
        if file is not None:
            answer["note"] = (
                f"Only this browser can use the address. For the user, name the file: {file}. "
                "To see how it looks, take a browser_screenshot."
            )
        return answer

    def request(self, operation: str, arguments: dict[str, Any], *, cancelled: Callable[[], bool]) -> dict[str, Any]:
        return self._request(operation, arguments, cancelled, _SECONDS)

    def close(self) -> None:
        self._closed = True
        self._engine.close()
        if self._files is not None:
            self._files.close()

    def _request(
        self, operation: str, arguments: dict[str, Any], cancelled: Callable[[], bool], timeout: float,
    ) -> dict[str, Any]:
        if self._closed:
            raise BrowserError("The browser of this conversation is closed")
        if operation == "open":
            self._front = ""
        with self._lock:
            self._refused.clear()
        if self._led_away():
            raise BrowserError(self._elsewhere())
        answer = self._engine.request(operation, arguments, timeout=timeout, cancelled=cancelled)
        self._front = answer.pop("front", "")
        if self._led_away():
            if operation not in {"open", "act"}:
                raise BrowserError(self._elsewhere())
            return {"url": self._front, "note": self._elsewhere()}
        requested = {_authority(url) for url in answer.pop("requested")}
        with self._lock:
            # The browser asks for addresses of its own accord too; only the page's are worth a word.
            blocked = sorted(self._refused & requested)[:_MAX_BLOCKED]
        if blocked:
            answer["blocked"] = blocked
            # The same failures in the browser's words say less.
            answer["news"] = [line for line in answer["news"] if not any(_mentions(line, item) for item in blocked)]
        return answer


    def _led_away(self) -> bool:
        """Whether the page in front belongs to a website nobody approved."""
        origin = _origin_of(self._front)
        if not self._web or origin is None or self._is_approved_site(origin):
            return False
        if self._rules(*origin, is_private_literal(origin[0])) != "allow":
            return True
        self._approved = origin
        return False

    def _elsewhere(self) -> str:
        return (
            f"The page led to another website: {self._front}. To see and use it, call browser_open with exactly this "
            "address; the page stays as it is, and the user is asked if needed."
        )


def _origin_of(url: str) -> Origin | None:
    try:
        return page_origin(url)
    except ValueError:
        return None


def _authority(url: str) -> str:
    try:
        parts = urlsplit(url)
        port = parts.port or {"https": 443, "wss": 443}.get(parts.scheme, 80)
        return format_authority(normalize_host(parts.hostname or "") or "", port)
    except ValueError:
        return ""


def _mentions(line: str, authority: str) -> bool:
    return any(_authority(word.strip("(),'\"")) == authority for word in line.split() if "://" in word)


__all__ = ["BrowserSession", "page_origin"]
