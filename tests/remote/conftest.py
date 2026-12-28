from __future__ import annotations

import socket
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect

from wright.infrastructure.persistence.remote_store import RemoteStore, encoded
from wright.infrastructure.remote.bridge import Console, RemoteBridge
from wright.interfaces.relay.server import create_relay

STATIC = Path(__file__).resolve().parents[2] / "src/wright/interfaces/web/static"


class Served:
    """An app on a port of its own, which can go away and come back."""

    def __init__(self, app: Callable[[], FastAPI]) -> None:
        self._app = app
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.start()

    def start(self) -> None:
        self._server = uvicorn.Server(uvicorn.Config(self._app(), host="127.0.0.1", port=self.port, log_level="error", timeout_graceful_shutdown=1))
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()
        wait_until(lambda: self._server.started, "the server did not start")

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(10)


def wait_until(what: Callable[[], object], problem: str, seconds: float = 10) -> None:
    until = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < until, problem
        time.sleep(0.02)


def fake_console() -> FastAPI:
    app = FastAPI()

    @app.api_route("/api/v1/{path:path}", methods=["GET", "POST", "DELETE"])
    async def answer(path: str, request: Request) -> Response:
        if request.cookies.get("signed") != "in":
            return Response(status_code=401)
        if path == "sessions/big/picture":
            return Response(b"p" * 300_000, media_type="image/png")
        body = await request.body()
        return Response(f"{request.method} {path} {request.url.query} {len(body)} {request.headers.get('origin')}")

    @app.websocket("/api/v1/sessions/{session}/stream")
    async def stream(line: WebSocket, session: str) -> None:
        await line.accept()
        await line.send_text(f"hello from {session} " + "x" * 100_000)
        try:
            while True:
                said = await line.receive_text()
                if said == "end":
                    await line.close(4000)
                    return
                await line.send_text(f"heard {len(said)}")
        except WebSocketDisconnect:
            pass

    return app


class Computer:
    def __init__(self, relay: str, console: str, folder: Path, password: str = "") -> None:
        self.relay = relay
        self.store = RemoteStore(folder)
        self.bridge = RemoteBridge(
            self.store, relay, password, Console(console, "signed=in"), version="1", name="My computer", retry=(0.1,),
        )

    def start(self) -> Computer:
        self.bridge.start()
        wait_until(lambda: self.store.status().get("state") in {"connected", "failed"}, "no connection to the relay")
        return self

    def code(self) -> str:
        identity = self.store.identity()
        return f"{self.relay}/c/{identity.channel}/#k={encoded(identity.public)}&i={self.store.invite()[0]}"


@pytest.fixture
def relay() -> Iterator[Served]:
    served = Served(lambda: create_relay(STATIC))
    yield served
    served.stop()


@pytest.fixture
def console() -> Iterator[Served]:
    served = Served(fake_console)
    yield served
    served.stop()


@pytest.fixture
def computer(relay: Served, console: Served, tmp_path: Path) -> Iterator[Computer]:
    here = Computer(relay.url, console.url, tmp_path / "remote").start()
    assert here.store.status()["state"] == "connected"
    yield here
    here.bridge.stop()
