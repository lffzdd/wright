"""The console shows pages of this machine, and says why one stays empty."""

from __future__ import annotations

import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from wright.interfaces.web.local_page import create_local_page_router, probe

CONSOLE = "http://127.0.0.1:9000"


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


@pytest.mark.parametrize(("headers", "state"), [
    ({}, "ok"),
    ({"X-Frame-Options": "SAMEORIGIN"}, "refused"),
    ({"Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'"}, "refused"),
    ({"Content-Security-Policy": "frame-ancestors 'self'"}, "refused"),
    ({"Content-Security-Policy": "default-src 'self'"}, "ok"),
    ({"Content-Security-Policy": "frame-ancestors http://127.0.0.1:*", "X-Frame-Options": "DENY"}, "ok"),
])
def test_a_page_may_forbid_being_shown_inside_another(serve, headers, state):
    assert probe(serve({"/": (200, headers)}), CONSOLE) == state


def test_an_error_page_is_still_a_page(serve):
    assert probe(serve({"/": (500, {})}), CONSOLE) == "ok"


def test_redirects_are_followed_on_this_machine_only(serve):
    base = serve({
        "/a": (302, {"Location": "/b?x=1"}), "/b?x=1": (200, {}),
        "/login": (302, {"Location": "https://accounts.example.com/"}), "/loop": (302, {"Location": "/loop"}),
    })
    assert probe(f"{base}/a", CONSOLE) == "ok"
    assert probe(f"{base}/login", CONSOLE) == "refused"
    assert probe(f"{base}/loop", CONSOLE) == "refused"


def test_nothing_listening_is_unreachable():
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    assert probe(f"http://127.0.0.1:{port}/", CONSOLE) == "unreachable"


def test_the_route_asks_only_this_machine_and_only_when_signed_in(serve):
    signed_in = True

    def require(_request: Request) -> None:
        if not signed_in:
            raise HTTPException(status_code=401)

    app = FastAPI()
    app.include_router(create_local_page_router(require))
    client = TestClient(app)
    ask = lambda url: client.get("/api/v1/local-page", params={"url": url})  # noqa: E731
    assert ask(serve({"/": (200, {})})).json() == {"state": "ok"}
    for url in ("http://example.com/", "http://localhost.example.com/", "file:///etc/passwd",
                "http://169.254.169.254/", "http://user@example.com:80/", "http://localhost:99999/"):
        assert ask(url).status_code == 400, url
    signed_in = False
    assert ask("http://localhost:1/").status_code == 401
