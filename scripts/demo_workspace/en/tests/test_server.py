import json
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from ledger.server import make_handler
from ledger.store import Store


def request_json(url: str, method: str = "GET", payload: dict | None = None) -> tuple[int, object]:
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as response:
        return response.status, json.loads(response.read())


class ServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        store = Store(Path(self._tmp.name) / "entries.json")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(store))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._tmp.cleanup()

    def test_post_then_list(self) -> None:
        status, created = request_json(
            f"{self.base_url}/api/entries",
            "POST",
            {"date": "2026-12-01", "kind": "expense", "category": "Dining", "amount": "9.9"},
        )
        self.assertEqual(status, 201)
        assert isinstance(created, dict)
        self.assertEqual(created["amount"], "9.90")
        _, entries = request_json(f"{self.base_url}/api/entries")
        assert isinstance(entries, list)
        self.assertEqual([e["id"] for e in entries], [created["id"]])

    def test_index_page_is_served(self) -> None:
        with urllib.request.urlopen(f"{self.base_url}/") as response:
            self.assertIn("Ledger", response.read().decode("utf-8"))
