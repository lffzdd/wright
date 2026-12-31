"""``wright open`` against a console that really listens."""

from __future__ import annotations

import threading
import time

import pytest
import uvicorn
from fastapi.testclient import TestClient

from tests.test_web_server import FakeManager
from wright.interfaces.cli import open_console
from wright.interfaces.web.auth import BootstrapAuth, web_secret
from wright.interfaces.web.ports import listen
from wright.interfaces.web.server import create_app


@pytest.fixture
def serve(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    running = []

    def start(auth: BootstrapAuth):
        app = create_app(FakeManager(), auth, static_dir=tmp_path)
        listener = listen(0)
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        running.append((server, thread))
        until = time.monotonic() + 10
        while not server.started and time.monotonic() < until:
            time.sleep(0.02)
        return listener.getsockname()[1], app

    yield start
    for server, thread in running:
        server.should_exit = True
        thread.join(10)


def test_it_opens_the_running_console_signed_in(serve, monkeypatch, capsys):
    port, app = serve(BootstrapAuth(secret=web_secret()))
    monkeypatch.setattr(open_console, "USUAL_PORTS", [port])
    opened: list[str] = []
    monkeypatch.setattr(open_console.webbrowser, "open", opened.append)

    assert open_console.run_open_command([]) == 0

    assert opened and opened[0] in capsys.readouterr().out
    token = opened[0].partition("#bootstrap=")[2]
    answer = TestClient(app).post(
        "/api/v1/auth/exchange", json={"token": token}, headers={"origin": "http://testserver"})
    assert answer.status_code == 200


def test_it_says_so_where_the_console_uses_another_secret_or_none_runs(serve, capsys):
    port, _app = serve(BootstrapAuth(secret=b"somebody else's"))
    assert open_console.run_open_command([str(port), "--no-open"]) == 1
    assert str(port) in capsys.readouterr().err
    with listen(0) as free:
        silent = free.getsockname()[1]
    assert open_console.run_open_command([str(silent), "--no-open"]) == 1
