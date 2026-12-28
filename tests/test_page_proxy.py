"""Pages of this machine as the console's frames see them: the same page, with one script added and its limits kept."""

from __future__ import annotations

import base64
import gzip
import hashlib
import http.client
import socket
import threading
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlsplit

import pytest

from wright.core.loopback import ThreadingLoopbackHTTPServer
from wright.interfaces.web.page_proxy import PageProxies, with_script

CONSOLE = "http://127.0.0.1:9000"
PAGE = b"<!doctype html><html><head lang=en><title>t</title></head><body>page</body></html>"
HTML = {"Content-Type": "text/html; charset=utf-8"}


class _Server(ThreadingLoopbackHTTPServer):
    """Answers by path and remembers what it was asked."""

    def __init__(self):
        self.pages: dict[str, tuple[int, dict[str, str], bytes]] = {}
        self.asked: list[tuple[str, str, dict[str, str], bytes]] = []
        super().__init__(("127.0.0.1", 0), _Handler)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        threading.Thread(target=self.serve_forever, daemon=True).start()


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: _Server

    def _answer(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.asked.append((self.command, self.path, dict(self.headers.items()), body))
        if self.headers.get("Upgrade") == "websocket":
            key = self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
            self.send_response(101)
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", base64.b64encode(hashlib.sha1(key.encode()).digest()).decode())
            self.end_headers()
            self.wfile.write(self.rfile.read(5))
            self.close_connection = True
            return
        status, headers, content = self.server.pages.get(self.path, (404, {}, b"none"))
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    do_GET = do_POST = do_HEAD = do_OPTIONS = do_PUT = _answer

    def log_message(self, *args):
        pass


@pytest.fixture
def servers():
    started: list[_Server] = []

    def start(**pages) -> _Server:
        server = _Server()
        server.pages = {f"/{name}".replace("/index", "/"): page for name, page in pages.items()}
        started.append(server)
        return server

    yield start
    for server in started:
        server.shutdown()
        server.server_close()


@pytest.fixture
def proxies(tmp_path):
    (tmp_path / "picker.js").write_text("picker()")
    pages = PageProxies(tmp_path / "picker.js")
    pages.shown_by(CONSOLE)
    yield pages
    pages.close()


def ask(base: str, path: str, method: str = "GET", body: bytes | None = None, **headers: str):
    parts = urlsplit(base)
    connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=10)
    try:
        connection.request(method, path, body, {name.replace("_", "-"): value for name, value in headers.items()})
        response = connection.getresponse()
        return response, response.read()
    finally:
        connection.close()


FRAME = {"Sec_Fetch_Dest": "iframe"}


def test_a_document_gets_the_script_before_its_own_and_only_the_console_may_frame_it(servers, proxies):
    site = servers(index=(200, {**HTML, "X-Frame-Options": "DENY", "ETag": "1"}, PAGE), data=(200, {"ETag": "1"}, PAGE))
    base = proxies.base(site.origin, "127.0.0.1")
    response, body = ask(base, "/", **FRAME)
    head, rest = body.split(b"</script>")
    assert head.startswith(b'<!doctype html><html><head lang=en><script src="/__wright/picker.js"')
    assert f'data-page="{site.origin}" data-consoles="{CONSOLE}"'.encode() in head
    assert rest == PAGE.split(b"<head lang=en>")[1]
    assert response.headers["Content-Security-Policy"] == f"frame-ancestors 'self' {CONSOLE}"
    # What was changed must not be kept as if it was the page's own.
    assert (response.headers["X-Frame-Options"], response.headers["ETag"]) == (None, None)
    response, body = ask(base, "/data", Sec_Fetch_Dest="empty")
    assert (body, response.headers["ETag"]) == (PAGE, "1")
    assert ask(base, "/__wright/picker.js")[1] == b"picker()"


@pytest.mark.parametrize("page", [b"<p>no head</p>", b"", b"<!-- a --><!DOCTYPE html>\n<html><p>x", b"x" * 100_000], ids=["no head", "empty", "comment first", "long"])
def test_a_document_without_a_head_is_whole_too(servers, proxies, page):
    site = servers(index=(200, {**HTML, "Content-Encoding": "gzip"}, gzip.compress(page)))
    response, body = ask(proxies.base(site.origin, "127.0.0.1"), "/", **FRAME)
    before, _, after = body.partition(b"<script src=")
    assert before + after.partition(b"</script>")[2] == page
    assert response.headers["Content-Encoding"] is None
    # Anything but white space, comments and the first tags before it would change how the page is read.
    assert before in {b"", b"<!-- a --><!DOCTYPE html>\n<html>"} or b"<!DOCTYPE" not in page


@pytest.mark.parametrize(("policy", "expected"), [
    ("script-src 'self' cdn.example.com", "script-src 'self' cdn.example.com 'self'"),
    ("script-src 'none'", "script-src 'self'"),
    ("default-src 'none'; img-src *", "script-src-elem 'self'; default-src 'none'; img-src *"),
    ("script-src 'nonce-a' 'strict-dynamic'", "script-src 'nonce-a' 'strict-dynamic' 'nonce-N'"),
    ("script-src 'unsafe-inline'; frame-ancestors 'none'; report-uri /r", "script-src 'unsafe-inline' 'self'"),
    ("img-src *", "img-src *"),
])
def test_a_policy_of_the_page_stays_and_lets_the_script_run(policy, expected):
    assert with_script(policy, "N", [CONSOLE]) == f"{expected}; frame-ancestors 'self' {CONSOLE}"


def test_the_server_sees_the_page_at_its_own_address_and_not_the_consoles_sign_in(servers, proxies):
    site = servers(save=(200, {"Set-Cookie": "a=1"}, b"ok"))
    base = proxies.base(site.origin, "127.0.0.1")
    response, _ = ask(
        base, "/save", "POST", b"x=1", Origin=base, Referer=f"{base}/form", Cookie="wright_web_session_9000=secret; b=2",
    )
    assert response.headers["Set-Cookie"] == "a=1"
    _, _, headers, body = site.asked[-1]
    assert (headers["Origin"], headers["Referer"], headers["Cookie"], body) == (site.origin, f"{site.origin}/form", "b=2", b"x=1")
    assert headers["Host"] == site.origin.removeprefix("http://")
    # Another site is not mistaken for the page.
    ask(base, "/save", "POST", b"", Origin="https://evil.example")
    assert site.asked[-1][2]["Origin"] == "https://evil.example"


def test_only_this_machines_names_are_answered(servers, proxies):
    site = servers(index=(200, HTML, PAGE))
    base = proxies.base(site.origin, "127.0.0.1")
    assert ask(base, "/", Host="evil.example")[0].status == 400
    assert site.asked == []


def test_a_redirect_stays_in_the_frame(servers, proxies):
    other = servers(login=(200, HTML, PAGE))
    site = servers(
        a=(302, {"Location": "/b?x=1"}, b""), c=(302, {"Location": f"{other.origin}/login"}, b""),
        d=(302, {"Location": "https://example.com/"}, b""),
    )
    base = proxies.base(site.origin, "localhost")
    assert ask(base, "/a")[0].headers["Location"].endswith("/b?x=1")
    moved = ask(base, "/c", Host=urlsplit(base).netloc)[0].headers["Location"]
    assert moved == f"{proxies.base(other.origin, 'localhost')}/login"
    assert ask(base, "/d")[0].headers["Location"] == "https://example.com/"


def test_another_server_decides_whether_the_page_may_ask_it(servers, proxies):
    site = servers(index=(200, HTML, PAGE))
    base = proxies.base(site.origin, "127.0.0.1")
    here = {"Origin": base}
    allowed = {"Access-Control-Allow-Origin": site.origin, "Access-Control-Allow-Headers": "content-type"}
    api = servers(
        open=(200, {"Access-Control-Allow-Origin": "*"}, b"open"), closed=(200, {}, b"closed"), mine=(200, allowed, b"mine"),
        private=(200, {**allowed, "Access-Control-Allow-Credentials": "true"}, b"private"),
    )
    to = lambda path, cookies="without": f"/__wright/{cookies}/http/{urlsplit(api.origin).netloc}{path}"  # noqa: E731
    assert ask(base, to("/open"), **here, Cookie="a=1")[1] == b"open"
    asked = api.asked[-1][2]
    assert (asked["Origin"], asked.get("Cookie")) == (site.origin, None)
    assert ask(base, to("/closed"), **here)[0].status == 403
    # With the user's cookies the server must name the page and say so.
    assert ask(base, to("/open", "with"), **here)[0].status == 403
    assert ask(base, to("/private", "with"), **here, Cookie="a=1")[1] == b"private"
    assert api.asked[-1][2]["Cookie"] == "a=1"
    # It is asked first about what a browser would ask first, and a "no" keeps the request away.
    json = {"Content_Type": "application/json"}
    assert ask(base, to("/mine"), "POST", b"{}", **here, **json)[1] == b"mine"
    question = api.asked[-2]
    assert (question[0], question[2]["Access-Control-Request-Headers"]) == ("OPTIONS", "content-type")
    before = len(api.asked)
    assert ask(base, to("/open"), "PUT", b"{}", **here)[0].status == 403
    assert [item[0] for item in api.asked[before:]] == ["OPTIONS"]


def test_other_pages_cannot_use_the_way_to_other_servers(servers, proxies):
    site, api = servers(), servers(open=(200, {"Access-Control-Allow-Origin": "*"}, b"open"))
    base = proxies.base(site.origin, "127.0.0.1")
    path = f"/__wright/without/http/{urlsplit(api.origin).netloc}/open"
    assert ask(base, path, Origin="https://evil.example")[0].status == 403
    assert ask(base, path, Sec_Fetch_Site="cross-site")[0].status == 403
    assert ask(base, path)[0].status == 403
    assert ask(base, "/__wright/without/http/example.com:80/", Origin=base)[0].status == 403
    assert api.asked == []


def test_a_socket_is_passed_on_both_ways(servers, proxies):
    site = servers()
    base = proxies.base(site.origin, "127.0.0.1")
    host = urlsplit(base).netloc
    with socket.create_connection(("127.0.0.1", urlsplit(base).port), timeout=10) as client:
        client.sendall((
            f"GET /live HTTP/1.1\r\nHost: {host}\r\nOrigin: {base}\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n"
            "Sec-WebSocket-Key: a\r\nSec-WebSocket-Version: 13\r\n\r\n"
            "hello"  # with the request: it must not stay behind in what was read for that
        ).encode())
        received = b""
        while piece := client.recv(4096):
            received += piece
    assert received.startswith(b"HTTP/1.1 101") and received.endswith(b"\r\n\r\nhello")
    assert site.asked[-1][2]["Origin"] == site.origin


def test_a_server_that_stopped_is_said_so_and_keeps_its_address(servers, proxies):
    site = servers(index=(200, HTML, PAGE))
    base = proxies.base(site.origin, "127.0.0.1")
    site.shutdown()
    site.server_close()
    assert ask(base, "/")[0].status == 502
    assert proxies.base(site.origin, "127.0.0.1") == base
    proxies.close()
    assert proxies.base(site.origin, "127.0.0.1") is None
