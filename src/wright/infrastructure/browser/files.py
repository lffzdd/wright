"""Shows files of the project in the browser without a server of the agent's.

A small read-only server on this computer. Its address holds a random name, and a
request that does not know the name gets nothing, so other programs and users of
this computer cannot read the project through it. Every file goes through ``read``,
which applies the user's rules; hidden files such as ``.env`` are never shown to a page.
"""

from __future__ import annotations

import html
import mimetypes
import secrets
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from ...core.file_urls import path_of

MAX_FILE_BYTES = 50_000_000
# What the system's own table may have wrong or not at all; a module of another type does not run.
_TYPES = {
    ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
    ".json": "application/json", ".wasm": "application/wasm", ".md": "text/plain; charset=utf-8", ".txt": "text/plain; charset=utf-8",
    ".csv": "text/plain; charset=utf-8", ".log": "text/plain; charset=utf-8",
}


def _hidden(relative: Path) -> bool:
    return any(part.startswith(".") for part in relative.parts)


class FolderPages:
    """The files around the page that was opened last, for one conversation's browser."""

    def __init__(self, read: Callable[[Path], bytes], project: Callable[[], Path], folder: Callable[[], str]) -> None:
        self._read = read
        self._project = project
        self._folder = folder
        self._name = f"files-{secrets.token_hex(8)}.localhost"
        self._server: ThreadingHTTPServer | None = None
        self._root = self._page_folder = Path()
        self._lock = threading.Lock()

    @property
    def port(self) -> int | None:
        return self._server.server_port if self._server is not None else None

    def find(self, named: str) -> Path | None:
        """The file that ``named`` means, or None when it is an address or there is no such file."""
        if named.startswith("file://"):
            parts = urlsplit(named)
            if parts.netloc not in {"", "localhost"}:
                return None
            named = path_of(parts.path)
        elif "://" in named or not named.strip():
            return None
        try:
            path = (Path(self._folder()) / Path(named).expanduser()).resolve()
            if path.is_dir():
                path = path / "index.html"
            return path if path.is_file() and not path.name.startswith(".") else None
        except (OSError, ValueError, RuntimeError):
            return None

    def address(self, page: Path) -> str:
        """Where the browser finds ``page``; raises ``PermissionError`` when the user's rules keep it closed."""
        self._read(page)
        project = self._project().resolve()
        # A page in a hidden folder, or outside the project, comes with its own folder only.
        inside = page.is_relative_to(project) and not _hidden(page.relative_to(project))
        with self._lock:
            self._root, self._page_folder = project if inside else page.parent, page.parent
            if self._server is None:
                self._server = _serve(self)
        return f"http://{self._name}:{self.port}/{quote(page.relative_to(self._root).as_posix())}"

    def content(self, host: str, target: str) -> tuple[str, bytes] | None:
        """Type and bytes of what a request asks for."""
        if host != f"{self._name}:{self.port}":
            return None
        root, folder = self._root, self._page_folder
        wanted = Path(unquote(urlsplit(target).path).lstrip("/"))
        if wanted.is_absolute() or _hidden(wanted):
            return None
        # A built site asks for /assets/…, meaning the folder it will be published from.
        between = [folder, *(parent for parent in folder.parents if parent.is_relative_to(root))]
        for base in dict.fromkeys((root, *between)):
            try:
                path = (base / wanted).resolve()
                if path.is_dir():
                    path = path / "index.html"
                if not path.is_file() or not path.is_relative_to(root) or _hidden(path.relative_to(root)):
                    continue
                kind = _TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
                return kind, self._read(path)
            except (OSError, ValueError):
                continue
        return None

    def close(self) -> None:
        with self._lock:
            server, self._server = self._server, None
        if server is not None:
            server.shutdown()
            server.server_close()


def _around_picture(target: str) -> bytes:
    """A page that shows an SVG file: opened by itself it has no text that could be read, not even its name."""
    source = html.escape(urlsplit(target).path)
    name = html.escape(unquote(urlsplit(target).path).rpartition("/")[2])
    return f'<!doctype html><title>{name}</title><body style="margin:0"><img src="{source}" alt="{name}">'.encode()


def _serve(pages: FolderPages) -> ThreadingHTTPServer:
    class Request(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            found = pages.content(self.headers.get("Host", ""), self.path)
            if found and found[0] == _TYPES[".svg"] and self.headers.get("Sec-Fetch-Dest") == "document":
                found = "text/html; charset=utf-8", _around_picture(self.path)
            kind, body = found or ("text/plain", b"There is no such file.")
            self.send_response(200 if found else 404)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Request)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, name="wright-pages", daemon=True).start()
    return server


__all__ = ["MAX_FILE_BYTES", "FolderPages"]
