"""Pages of this machine shown in the console, with the script that lets the user point at them.

A frame cannot be looked into from outside, so the console shows a page through
a small server of its own: it passes everything on to the page's server and adds
one script to each document. The page keeps the limits it has in a browser:

- The server sees its own address as ``Origin`` and ``Referer``, and never the
  console's sign-in, which a browser would send to every port of the same host.
- Requests of the page to other servers on this machine would now come from
  another origin than the one those servers allow. The script sends them here,
  and the answer is given only when the other server allows the page's own
  origin (``cross_origin.py``).
- Only the console, and the page itself, may show these pages in a frame.
"""

from __future__ import annotations

import hashlib
import http.client
import re
import secrets
import select
import socket
import ssl
import threading
import zlib
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from ...core.logger import get_logger
from ...core.loopback import ThreadingLoopbackHTTPServer
from .auth import COOKIE_NAME
from .cross_origin import allows, needs_question, question

logger = get_logger(__name__)

LOCAL_HOSTS = ("localhost", "127.0.0.1")
OWN_PATH = "/__wright/"
_MAX_PROXIES = 24
_CONNECT_SECONDS, _IDLE_SECONDS = 5.0, 600.0
_HEAD_BYTES = 65_536
_CHUNK = 65_536
_HOP = frozenset({
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "proxy-connection",
    "te", "trailer", "transfer-encoding", "upgrade",
})
_HEAD = re.compile(rb"<head(?:\s[^>]*)?>", re.IGNORECASE)
# Where the script sends what the page asks of another server: with the user's cookies, or without.
_RELAYED = re.compile(rf"{OWN_PATH}(with|without)/(https?)/((?:localhost|127\.0\.0\.1):\d+)(/.*)")
_SPACE = rb"(?:\s|<!--.*?-->)*"
_BEFORE = re.compile(
    _SPACE + rb"(?:<!doctype[^>]*>)?" + _SPACE + rb"(?:<html(?:\s[^>]*)?>)?", re.IGNORECASE | re.DOTALL,
)


def local_origin(url: str) -> str | None:
    """``http://localhost:3000`` of an address on this machine, or None for any other."""
    try:
        parts = urlsplit(url)
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or parts.hostname not in LOCAL_HOSTS:
        return None
    return f"{parts.scheme}://{parts.hostname}:{port}"


def _written(origin: str) -> str:
    """An origin as a browser writes it, without the usual port."""
    return re.sub(r"(?<=^http:)(//[^:/]+):80$|(?<=^https:)(//[^:/]+):443$", lambda found: found[1] or found[2], origin)


def _framed_by(consoles: list[str]) -> str:
    return f"frame-ancestors 'self' {' '.join(consoles)}"


def with_script(policy: str, nonce: str, consoles: list[str]) -> str:
    """A page's Content-Security-Policy that also lets our script run and only the console frame the page."""
    kept = []
    directives = [item.split() for item in policy.split(";") if item.split()]
    names = {item[0].lower() for item in directives}
    script = next((name for name in ("script-src-elem", "script-src", "default-src") if name in names), None)
    for name, *values in directives:
        if name.lower() in {"frame-ancestors", "sandbox", "report-uri", "report-to"}:
            continue
        kept.append(" ".join([name, *values]))
        if name.lower() == script:
            others = [value for value in values if value.lower() != "'none'"]
            # A nonce or 'strict-dynamic' makes the browser ignore addresses; a nonce of ours would end 'unsafe-inline'.
            strict = any(value.startswith(("'nonce-", "'sha", "'strict")) for value in values)
            own = f"'nonce-{nonce}'" if strict else "'self'"
            kept[-1] = " ".join(["script-src-elem" if script == "default-src" else name, *others, own])
            if script == "default-src":
                kept.append(" ".join([name, *values]))
    kept.append(_framed_by(consoles))
    return "; ".join(kept)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = _IDLE_SECONDS
    server: PageProxy

    def log_message(self, *_args: object) -> None:
        pass

    def handle(self) -> None:
        try:
            super().handle()
        except OSError:  # the browser went away
            self.close_connection = True

    def _pass_on(self) -> None:
        proxy = self.server
        if self.headers.get("Host") not in {f"{host}:{proxy.server_port}" for host in LOCAL_HOSTS}:
            self._say(400, "invalid host")
            return
        if self.path.startswith(OWN_PATH):
            self._own()
            return
        target = urlsplit(proxy.target)
        if self.headers.get("Upgrade", "").lower() == "websocket":
            self._tunnel(target.scheme, target.netloc, self.path)
            return
        self._forward(target.scheme, target.netloc, self.path)

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _pass_on

    def _own(self) -> None:
        name = self.path[len(OWN_PATH):].partition("?")[0]
        if name == "picker.js":
            try:
                script = self.server.script.read_bytes()
            except OSError:
                self._say(404, "not built")
                return
            self._answer(200, script, "text/javascript; charset=utf-8")
            return
        found = _RELAYED.fullmatch(self.path)
        if found is None or not self._from_the_page():
            self._say(403, "not allowed")
            return
        sign_in, scheme, netloc, path = found.groups()
        if self.headers.get("Upgrade", "").lower() == "websocket":
            self._tunnel(scheme, netloc, path)
            return
        self._forward(scheme, netloc, path, relayed=sign_in)

    def _from_the_page(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is not None:
            return origin == f"http://{self.headers['Host']}"
        return self.headers.get("Sec-Fetch-Site") == "same-origin"

    # To the other server ----------------------------------------------------

    def _sent_headers(self, netloc: str, *, cookies: bool = True) -> list[tuple[str, str]]:
        """The browser's headers as the page's server would get them without us."""
        here, there = f"http://{self.headers['Host']}", _written(self.server.target)
        sent = [("Host", _written(f"http://{netloc}")[7:])]
        for name, value in self.headers.items():
            low = name.lower()
            if low in _HOP or low in {"host", "accept-encoding", "content-length", "expect"} or (low == "cookie" and not cookies):
                continue
            if low == "cookie":
                value = "; ".join(item for item in value.split("; ") if not item.startswith(COOKIE_NAME))
                if not value:
                    continue
            elif low == "origin" and value == here:
                value = there
            elif low == "referer" and value.startswith(here):
                value = there + value[len(here):]
            sent.append((name, value))
        return sent

    def _body(self) -> Iterator[bytes]:
        if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
            while size := int(self.rfile.readline().split(b";")[0], 16):
                yield self.rfile.read(size)
                self.rfile.readline()
            while self.rfile.readline().strip():
                pass
            return
        left = int(self.headers.get("Content-Length") or 0)
        while left > 0 and (piece := self.rfile.read(min(left, _CHUNK))):
            left -= len(piece)
            yield piece

    def _forward(self, scheme: str, netloc: str, path: str, *, relayed: str = "") -> None:
        origin, there = _written(self.server.target), f"{scheme}://{netloc}"
        cross, cookies = bool(relayed), relayed != "without"
        connection, answered = None, False
        try:
            connection = _connected(scheme, netloc)
            if cross and needs_question(self.command, self.headers):
                asked = question(self.command, self.headers, origin)
                connection.request("OPTIONS", path, headers=asked)
                answer = connection.getresponse()
                answer.read()
                if not (200 <= answer.status < 300 and allows(
                    answer.headers, origin, self.command, self.headers, cookies=cookies,
                )):
                    self.close_connection = True  # its body was not read
                    self._say(403, "the other server does not allow this page's origin")
                    return
            headers = self._sent_headers(netloc, cookies=cookies)
            connection.putrequest(self.command, path, skip_host=True, skip_accept_encoding=True)
            for name, value in headers:
                if not (cross and name.lower() == "origin"):
                    connection.putheader(name, value.encode("latin-1", "replace"))
            if cross:
                connection.putheader("Origin", origin)
            connection.putheader("Accept-Encoding", "identity")
            length = self.headers.get("Content-Length")
            chunked = "chunked" in self.headers.get("Transfer-Encoding", "").lower()
            if chunked:
                connection.putheader("Transfer-Encoding", "chunked")
            elif length is not None:
                connection.putheader("Content-Length", length)
            connection.endheaders()
            for piece in self._body():
                connection.send(b"%x\r\n%s\r\n" % (len(piece), piece) if chunked else piece)
            if chunked:
                connection.send(b"0\r\n\r\n")
            response = connection.getresponse()
            if cross and not allows(response.headers, origin, cookies=cookies):
                self._say(403, "the other server does not allow this page's origin")
                return
            answered = True
            self._give_back(response, there + path, relayed, document=not cross and self._wants_document())
        except (OSError, http.client.HTTPException, ValueError):
            self.close_connection = True
            if not answered:
                self._say(502, "the page's server does not answer")
        finally:
            if connection is not None:
                connection.close()

    def _wants_document(self) -> bool:
        kind = self.headers.get("Sec-Fetch-Dest")
        if kind is not None:
            return kind in {"document", "iframe", "frame"}
        return "text/html" in self.headers.get("Accept", "")

    # Back to the browser ----------------------------------------------------

    def _give_back(self, response: http.client.HTTPResponse, url: str, relayed: str, *, document: bool) -> None:
        proxy, headers = self.server, response.headers
        encoding = (headers.get("Content-Encoding") or "identity").lower()
        pieces: Iterator[bytes] = iter(lambda: response.read1(_CHUNK), b"")
        inject = (
            document and headers.get_content_type() == "text/html" and encoding in {"identity", "gzip", "deflate"}
            and self.command != "HEAD" and response.status not in {204, 304}
        )
        nonce = secrets.token_urlsafe(18)
        if inject:
            tag = (
                f'<script src="{OWN_PATH}picker.js" nonce="{nonce}" data-page="{_written(proxy.target)}"'
                f' data-consoles="{" ".join(proxy.consoles)}"></script>'
            )
            pieces = _inject(_plain(pieces, encoding), tag.encode())
        self.send_response_only(response.status, response.reason)
        policies = False
        for name, value in headers.items():
            low = name.lower()
            if low in _HOP or low in {"x-frame-options", "content-security-policy-report-only"}:
                continue
            if inject and low in {"content-length", "content-encoding", "etag", "last-modified"}:
                continue
            if low == "content-security-policy":
                policies = True
                value = ", ".join(with_script(item, nonce, proxy.consoles) for item in value.split(","))
            elif low == "location":
                value = self._here(urljoin(url, value), relayed)
            elif low == "set-cookie" and relayed == "without":
                continue
            elif low == "strict-transport-security":
                continue  # would close every other server on this host name
            self.send_header(name, value)
        if document and not policies:
            self.send_header("Content-Security-Policy", _framed_by(proxy.consoles))
        if inject:
            self.send_header("Cache-Control", "no-store")
        empty = self.command == "HEAD" or response.status in {204, 304} or 100 <= response.status < 200
        chunked = not empty and (inject or headers.get("Content-Length") is None)
        if chunked:
            self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        if empty:
            return
        for piece in pieces:
            if piece:
                self.wfile.write(b"%x\r\n%s\r\n" % (len(piece), piece) if chunked else piece)
        if chunked:
            self.wfile.write(b"0\r\n\r\n")

    def _here(self, url: str, relayed: str) -> str:
        """Where a redirect goes, by the address the frame uses for it."""
        origin = local_origin(url)
        if origin is None:
            return url
        parts = urlsplit(url)
        rest = url[url.index(parts.netloc) + len(parts.netloc):]
        if relayed:
            return f"{OWN_PATH}{relayed}/{origin.replace('://', '/')}{rest if rest.startswith('/') else f'/{rest}'}"
        base = self.server.pages.base(origin, self.headers["Host"].partition(":")[0])
        return url if base is None else base + rest

    def _tunnel(self, scheme: str, netloc: str, path: str) -> None:
        """A connection both sides talk on, such as the one that reloads a page after an edit."""
        self.close_connection = True
        lines = [f"GET {path} HTTP/1.1", "Connection: Upgrade", "Upgrade: websocket"]
        lines += [f"{name}: {value}" for name, value in self._sent_headers(netloc)]
        try:
            there = _socket(scheme, netloc)
        except OSError:
            self._say(502, "the page's server does not answer")
            return
        with there:
            there.sendall("\r\n".join([*lines, "", ""]).encode("latin-1", "replace"))
            here = self.connection
            here.settimeout(0)
            if early := self.rfile.peek():  # came along with the request
                there.sendall(early)
            here.settimeout(None)
            there.settimeout(None)
            while True:
                pending = isinstance(there, ssl.SSLSocket) and there.pending()
                ready = [there] if pending else select.select([here, there], [], [])[0]
                for source in ready:
                    data = source.recv(_CHUNK)
                    if not data:
                        return
                    (there if source is here else here).sendall(data)

    def _say(self, status: int, text: str) -> None:
        self._answer(status, text.encode(), "text/plain; charset=utf-8")

    def _answer(self, status: int, body: bytes, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)


def _own_certificates() -> ssl.SSLContext:
    """Servers on this machine often use a certificate they made themselves."""
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def connect(scheme: str, netloc: str, seconds: float = _CONNECT_SECONDS) -> http.client.HTTPConnection:
    """A connection that is not open yet to a server of this machine."""
    if scheme == "https":
        return http.client.HTTPSConnection(netloc, timeout=seconds, context=_own_certificates())
    return http.client.HTTPConnection(netloc, timeout=seconds)


def _connected(scheme: str, netloc: str) -> http.client.HTTPConnection:
    connection = connect(scheme, netloc)
    connection.connect()
    connection.timeout = _IDLE_SECONDS  # a page may take its time, and events come when they come
    connection.sock.settimeout(_IDLE_SECONDS)
    return connection


def _socket(scheme: str, netloc: str) -> socket.socket:
    host, _, port = netloc.rpartition(":")
    plain = socket.create_connection((host, int(port)), timeout=_CONNECT_SECONDS)
    return _own_certificates().wrap_socket(plain, server_hostname=host) if scheme == "https" else plain


def _plain(pieces: Iterator[bytes], encoding: str) -> Iterator[bytes]:
    if encoding == "identity":
        yield from pieces
        return
    unpack = zlib.decompressobj(47)  # gzip or zlib, whichever it is
    for piece in pieces:
        yield unpack.decompress(piece)
    yield unpack.flush()


def _inject(pieces: Iterator[bytes], tag: bytes) -> Iterator[bytes]:
    """The document with the script before all others, passed on as it comes."""
    start = b""
    for piece in pieces:
        start += piece
        if _HEAD.search(start) or len(start) > _HEAD_BYTES:
            break
    found = _HEAD.search(start) or _BEFORE.match(start)
    at = found.end() if found else 0
    yield start[:at] + tag + start[at:]
    yield from pieces


class PageProxy(ThreadingLoopbackHTTPServer):
    """One server of this machine, as the console's frames see it."""

    def __init__(self, target: str, port: int, pages: PageProxies) -> None:
        self.target, self.pages = target, pages
        self.consoles, self.script = pages.consoles, pages.script
        super().__init__(("127.0.0.1", port), _Handler)

    def handle_error(self, request: object, client_address: object) -> None:
        logger.debug("a page's request failed", exc_info=True)


class PageProxies:
    """The proxies of one console, one for each server whose pages it shows."""

    def __init__(self, script: Path) -> None:
        self.script = script
        self.consoles: list[str] = []
        self._proxies: dict[str, PageProxy] = {}
        self._lock = threading.Lock()
        self._closed = False

    def shown_by(self, console: str) -> None:
        if console not in self.consoles:
            self.consoles.append(console)

    def base(self, origin: str, host: str) -> str | None:
        """The address that stands for ``origin`` in a frame, on the console's own host name so that cookies work.

        None when no server can be started for it.
        """
        with self._lock:
            if self._closed:
                return None
            proxy = self._proxies.pop(origin, None) or self._start(origin)
            if proxy is None:
                return None
            self._proxies[origin] = proxy  # the last one used is the last one closed
            if len(self._proxies) > _MAX_PROXIES:
                self._stop(self._proxies.pop(next(iter(self._proxies))))
        return f"http://{host}:{proxy.server_port}"

    def _start(self, origin: str) -> PageProxy | None:
        # The same port each time: what a page keeps in the browser belongs to its address.
        first = 41_000 + int(hashlib.sha256(origin.encode()).hexdigest(), 16) % 8_000
        for port in (first, first + 8_000, 0):
            try:
                proxy = PageProxy(origin, port, self)
            except OSError:
                continue
            threading.Thread(target=proxy.serve_forever, name=f"page-proxy-{proxy.server_port}", daemon=True).start()
            return proxy
        return None

    @staticmethod
    def _stop(proxy: PageProxy) -> None:
        proxy.shutdown()
        proxy.server_close()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            proxies, self._proxies = list(self._proxies.values()), {}
        for proxy in proxies:
            self._stop(proxy)


__all__ = ["LOCAL_HOSTS", "OWN_PATH", "PageProxies", "connect", "local_origin", "with_script"]
