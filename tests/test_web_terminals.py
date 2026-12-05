from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from wright.application.command.user_terminals import UserTerminals
from wright.interfaces.web.auth import COOKIE_NAME, BootstrapAuth
from wright.interfaces.web.server import create_app

from .test_user_terminals import FakeLauncher

ORIGIN = {"origin": "http://testserver"}


class CatalogManager:
    def __init__(self, root):
        self.root = root

    def _catalog(self):
        return SimpleNamespace(get=lambda _registered_id: {"root": str(self.root)})

    def shutdown(self):
        pass


@pytest.fixture
def client(tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<main>Wright</main>")
    launcher = FakeLauncher()
    app = create_app(CatalogManager(tmp_path), BootstrapAuth("secret"), static_dir=static,
                     terminals=UserTerminals(launcher))
    with TestClient(app) as test_client:
        test_client.post("/api/v1/auth/exchange", json={"token": "secret"}, headers=ORIGIN)
        assert COOKIE_NAME in test_client.cookies
        test_client.launcher = launcher
        yield test_client


def test_terminal_api_needs_sign_in(tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<main/>")
    app = create_app(CatalogManager(tmp_path), BootstrapAuth("secret"), static_dir=static,
                     terminals=UserTerminals(FakeLauncher()))
    anonymous = TestClient(app)

    assert anonymous.get("/api/v1/workspaces/ws/terminals").status_code == 401
    assert anonymous.post("/api/v1/workspaces/ws/terminals", json={}, headers=ORIGIN).status_code == 401


def test_open_list_rename_and_close_a_terminal(client, tmp_path):
    opened = client.post("/api/v1/workspaces/ws/terminals", json={"cols": 100, "rows": 30}, headers=ORIGIN).json()
    assert opened["cwd"] == str(tmp_path.resolve())
    assert client.launcher.spawned[0][1:3] == (100, 30)

    listed = client.get("/api/v1/workspaces/ws/terminals").json()
    assert listed["available"] is True
    assert [row["terminal_id"] for row in listed["terminals"]] == [opened["terminal_id"]]

    renamed = client.patch(f"/api/v1/terminals/{opened['terminal_id']}", json={"title": "server"}, headers=ORIGIN)
    assert renamed.json()["title"] == "server"
    assert client.delete(f"/api/v1/terminals/{opened['terminal_id']}", headers=ORIGIN).json()["closed"] is True
    assert client.get("/api/v1/workspaces/ws/terminals").json()["terminals"] == []
    assert client.delete(f"/api/v1/terminals/{opened['terminal_id']}", headers=ORIGIN).status_code == 404


def test_stream_carries_input_output_resize_and_exit(client):
    terminal_id = client.post("/api/v1/workspaces/ws/terminals", json={}, headers=ORIGIN).json()["terminal_id"]
    process = client.launcher.spawned[0][3]

    with client.websocket_connect(f"/api/v1/terminals/{terminal_id}/stream", headers=ORIGIN) as socket:
        socket.send_json({"type": "resize", "cols": 120, "rows": 40})
        socket.send_json({"type": "input", "data": "ls\r"})
        assert socket.receive_json() == {"type": "output", "data": "ls\r"}
        assert process.sizes[-1] == (120, 40)
        process.output.put(b"\x1b]133;C\x07")
        assert socket.receive_json() == {"type": "output", "data": "\x1b]133;C\x07"}
        assert socket.receive_json() == {"type": "busy", "busy": True}
        process.finish(0)
        assert socket.receive_json() == {"type": "exit", "code": 0}

    # Reattaching replays what was printed.
    with client.websocket_connect(f"/api/v1/terminals/{terminal_id}/stream", headers=ORIGIN) as socket:
        assert socket.receive_json() == {"type": "output", "data": "ls\r\x1b]133;C\x07"}
        assert socket.receive_json() == {"type": "exit", "code": 0}


def test_stream_refuses_another_origin_and_unknown_terminals(client):
    terminal_id = client.post("/api/v1/workspaces/ws/terminals", json={}, headers=ORIGIN).json()["terminal_id"]

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/api/v1/terminals/{terminal_id}/stream",
                                      headers={"origin": "http://evil.example"}) as socket:
            socket.receive_json()
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/v1/terminals/term-missing/stream", headers=ORIGIN) as socket:
            socket.receive_json()


def test_unavailable_platform_is_reported(tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<main/>")
    app = create_app(CatalogManager(tmp_path), BootstrapAuth("secret"), static_dir=static,
                     terminals=UserTerminals(FakeLauncher("Interactive terminals need macOS or Linux.")))
    with TestClient(app) as test_client:
        test_client.post("/api/v1/auth/exchange", json={"token": "secret"}, headers=ORIGIN)
        listed = test_client.get("/api/v1/workspaces/ws/terminals").json()
        assert listed == {"available": False, "reason": "Interactive terminals need macOS or Linux.", "terminals": []}
        refused = test_client.post("/api/v1/workspaces/ws/terminals", json={}, headers=ORIGIN)
        assert refused.status_code == 409
