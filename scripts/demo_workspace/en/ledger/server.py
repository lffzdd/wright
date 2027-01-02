"""JSON API and static page using only the Python standard library."""

from __future__ import annotations

import argparse
import json
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .store import Store
from .summary import balance, by_category

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


def make_handler(store: Store) -> type[SimpleHTTPRequestHandler]:
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, directory=str(STATIC_DIR), **kwargs)

        def do_GET(self) -> None:
            if self.path == "/api/entries":
                self._json([e.to_dict() for e in store.list()])
            elif self.path == "/api/summary":
                entries = store.list()
                self._json({"balance": balance(entries), "by_category": by_category(entries)})
            else:
                super().do_GET()

        def do_POST(self) -> None:
            if self.path != "/api/entries":
                self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
                return
            length = int(self.headers.get("Content-Length", 0))
            try:
                data = json.loads(self.rfile.read(length) or b"{}")
                entry = store.add(data)
            except (ValueError, KeyError) as exc:
                self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            self._json(entry.to_dict(), HTTPStatus.CREATED)

        def do_DELETE(self) -> None:
            prefix = "/api/entries/"
            if not self.path.startswith(prefix) or not self.path[len(prefix):].isdigit():
                self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
                return
            if store.delete(int(self.path[len(prefix):])):
                self._json({"ok": True})
            else:
                self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

        def _json(self, payload: object, status: HTTPStatus = HTTPStatus.OK) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Ledger preview server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(Store()))
    print(f"Ledger: http://{args.host}:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
