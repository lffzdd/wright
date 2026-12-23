"""Small HTTP servers for this machine only."""

from __future__ import annotations

from http.server import HTTPServer
from socketserver import TCPServer, ThreadingMixIn


class LoopbackHTTPServer(HTTPServer):
    """``http.server`` looks up the host name of its address when it starts.

    Nothing here uses that name, and where name lookups are slow, starting
    would take up to half a minute.
    """

    def server_bind(self) -> None:
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class ThreadingLoopbackHTTPServer(ThreadingMixIn, LoopbackHTTPServer):
    daemon_threads = True


__all__ = ["LoopbackHTTPServer", "ThreadingLoopbackHTTPServer"]
