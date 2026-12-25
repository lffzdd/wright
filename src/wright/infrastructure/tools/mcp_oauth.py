"""Loopback OAuth with MCP SDK validation and endpoint-scoped credentials."""

from __future__ import annotations

import asyncio
import hashlib
import json
import queue
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlsplit

from ...core.file_lock import FileLock
from ...core.lazy_import import lazy_module
from ...core.loopback import ThreadingLoopbackHTTPServer
from ...core.paths import wright_home
from ..permission_transaction import atomic_write

if TYPE_CHECKING:
    from mcp.client.auth import OAuthClientProvider
    from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

# See mcp_client: the SDK is loaded when a server is contacted.
mcp_client_auth = lazy_module("mcp.client.auth")
mcp_auth = lazy_module("mcp.shared.auth")


class OAuthStorage:
    def __init__(self, config_file: Path, name: str, endpoint: str, *, staged: bool = False):
        key = hashlib.sha256(f"{config_file.resolve()}\0{name}\0{endpoint}".encode()).hexdigest()
        self.path = wright_home() / "mcp-oauth" / f"{key}.json"
        self._staged: dict | None = {} if staged else None

    def _read(self) -> dict:
        if self._staged is not None:
            return self._staged
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}

    def _save(self, field: str, data) -> None:
        value = data.model_dump(mode="json")
        if self._staged is not None:
            self._staged[field] = value
            return
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with FileLock(self.path.with_suffix(".lock")):
            current = self._read()
            current[field] = value
            atomic_write(self.path, json.dumps(current).encode())

    def commit(self) -> None:
        if self._staged is None or "tokens" not in self._staged:
            return
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with FileLock(self.path.with_suffix(".lock")):
            atomic_write(self.path, json.dumps(self._staged).encode())

    async def get_tokens(self) -> OAuthToken | None:
        value = self._read().get("tokens")
        return mcp_auth.OAuthToken.model_validate(value) if value else None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self._save("tokens", tokens)

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        value = self._read().get("client")
        return mcp_auth.OAuthClientInformationFull.model_validate(value) if value else None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self._save("client", client_info)


class OAuthBrowser:
    """Accept only a state-bearing response from the browser on loopback."""

    def __init__(self):
        self.expected_state = ""
        self.responses: queue.Queue = queue.Queue(maxsize=1)
        browser = self

        class Callback(BaseHTTPRequestHandler):
            def log_message(self, *_args) -> None:
                return

            def do_GET(self) -> None:
                url = urlsplit(self.path)
                values = parse_qs(url.query)
                state = values.get("state", [""])[0]
                code = values.get("code", [""])[0]
                valid = url.path == "/callback" and browser.expected_state and state == browser.expected_state
                if valid:
                    browser.expected_state = ""
                    browser.responses.put_nowait((code, state))
                self.send_response(200 if valid else 400)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"Return to Wright to see the authorization result." if valid else b"Invalid callback.")

        self.server = ThreadingLoopbackHTTPServer(("127.0.0.1", 0), Callback)
        self.redirect_uri = f"http://127.0.0.1:{self.server.server_port}/callback"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    async def redirect(self, url: str) -> None:
        target = urlsplit(url)
        if target.scheme != "https" and not (target.scheme == "http" and target.hostname in {"127.0.0.1", "localhost"}):
            raise ValueError("MCP OAuth requires an HTTPS authorization endpoint")
        self.expected_state = parse_qs(target.query).get("state", [""])[0]
        if not self.expected_state or not webbrowser.open(url):
            raise RuntimeError("Could not open the MCP authorization page")

    async def callback(self) -> tuple[str, str]:
        code, state = await asyncio.to_thread(self.responses.get, True, 115)
        if not code:
            raise ValueError("MCP authorization was declined")
        return code, state


def oauth_provider(endpoint: str, storage: OAuthStorage, browser: OAuthBrowser | None = None) -> OAuthClientProvider:
    metadata = mcp_auth.OAuthClientMetadata(
        redirect_uris=[browser.redirect_uri] if browser else None,
        client_name="Wright", token_endpoint_auth_method="none",
    )
    return mcp_client_auth.OAuthClientProvider(
        endpoint, metadata, storage, timeout=120,
        redirect_handler=browser.redirect if browser else None,
        callback_handler=browser.callback if browser else None,
    )
