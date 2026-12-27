"""The console asks whether a page of this machine answers, and where a frame shows it."""

from __future__ import annotations

import re
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from wright.interfaces.web.local_page import create_local_page_router, probe
from wright.interfaces.web.page_proxy import PageProxies


@pytest.fixture
def serve():
    """Starts a server whose pages answer with the given status and headers, by path."""
    servers = []

    def start(pages: dict[str, tuple[int, dict[str, str]]]) -> str:
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                status, headers = pages[self.path]
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.end_headers()

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_port}"

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_an_error_page_is_still_a_page(serve):
    assert probe(serve({"/": (500, {})})) == "ok"


def test_redirects_are_followed_on_this_machine_only(serve):
    base = serve({
        "/a": (302, {"Location": "/b?x=1"}), "/b?x=1": (200, {}),
        "/login": (302, {"Location": "https://accounts.example.com/"}), "/loop": (302, {"Location": "/loop"}),
    })
    assert probe(f"{base}/a") == "ok"
    assert probe(f"{base}/login") == "refused"
    assert probe(f"{base}/loop") == "refused"


def test_nothing_listening_is_unreachable():
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    assert probe(f"http://127.0.0.1:{port}/") == "unreachable"


def test_the_route_asks_only_this_machine_and_only_when_signed_in(serve, tmp_path):
    signed_in = True

    def require(_request: Request) -> None:
        if not signed_in:
            raise HTTPException(status_code=401)

    app = FastAPI()
    pages = PageProxies(tmp_path / "picker.js")
    app.include_router(create_local_page_router(require, pages))
    client = TestClient(app)
    ask = lambda url: client.get("/api/v1/local-page", params={"url": url})  # noqa: E731
    answer = ask(serve({"/a?b=1": (200, {})}) + "/a?b=1#c").json()
    assert (answer["state"], pages.consoles) == ("ok", ["http://testserver"])
    # On the console's own host name, and with the rest of the address as it was.
    assert re.fullmatch(r"http://testserver:\d+/a\?b=1#c", answer["frame"])
    for url in ("http://example.com/", "http://localhost.example.com/", "file:///etc/passwd",
                "http://169.254.169.254/", "http://user@example.com:80/", "http://localhost:99999/"):
        assert ask(url).status_code == 400, url
    signed_in = False
    assert ask("http://localhost:1/").status_code == 401
    pages.close()
