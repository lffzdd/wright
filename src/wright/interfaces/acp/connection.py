"""JSON-RPC 2.0 over newline-delimited standard input and output.

Nothing here knows ACP methods. One thread reads and one writes, so an agent
thread never waits for a client that is slow to read, and both sides can have
requests open at the same time.
"""

from __future__ import annotations

import json
import os
import queue
import sys
import threading
from collections.abc import Callable, Iterator
from typing import Any

from ...core.logger import get_logger

logger = get_logger(__name__)

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
CANCELLED = -32800
AUTH_REQUIRED = -32000
NOT_FOUND = -32002

_CHUNK = 64 * 1024

Reply = Callable[[Any, Any], None]


class RpcError(Exception):
    """Becomes the error response of the request being handled."""

    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data

    def to_dict(self) -> dict[str, Any]:
        body = {"code": self.code, "message": self.message}
        return body if self.data is None else {**body, "data": self.data}


def claim_standard_streams() -> tuple[int, int]:
    """Take standard input and output for the protocol and return their descriptors.

    A stray ``print``, a library or a child process that inherits descriptor 1
    then writes to standard error, and none of them can read the client's messages.
    """
    sys.stdout.flush()
    source, sink = os.dup(0), os.dup(1)
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return source, sink


class Connection:
    """Sends messages, and matches responses to the requests this side made."""

    def __init__(self, source: int, sink: int, *, on_lost: Callable[[], None]) -> None:
        self._source = source
        self._sink = sink
        self._on_lost = on_lost
        self._outgoing: queue.Queue[bytes | None] = queue.Queue()
        self._lock = threading.Lock()
        self._next_id = 0
        self._waiting: dict[int, Reply] = {}
        self._writer = threading.Thread(target=self._write, name="acp-writer", daemon=True)
        self._writer.start()

    def messages(self) -> Iterator[Any]:
        """Decoded messages until the client closes its end. Undecodable lines are answered here."""
        partial: list[bytes] = []
        while True:
            try:
                chunk = os.read(self._source, _CHUNK)
            except OSError:
                return
            if not chunk:
                return
            if b"\n" not in chunk:  # a long message, such as an image, arrives in many pieces
                partial.append(chunk)
                continue
            *lines, rest = b"".join((*partial, chunk)).split(b"\n")
            partial = [rest]
            for line in lines:
                if not line.strip():
                    continue
                try:
                    yield json.loads(line.decode("utf-8"))
                except (ValueError, RecursionError):
                    self.respond_error(None, RpcError(PARSE_ERROR, "Parse error"))

    def notify(self, method: str, params: dict[str, Any]) -> None:
        self._send({"method": method, "params": params})

    def request(self, method: str, params: dict[str, Any], on_reply: Reply) -> int:
        """Ask the client. ``on_reply(result, error)`` runs on the reader thread."""
        with self._lock:
            self._next_id += 1
            request_id = self._next_id
            self._waiting[request_id] = on_reply
        self._send({"id": request_id, "method": method, "params": params})
        return request_id

    def withdraw(self, request_id: int, *, tell: bool = True) -> None:
        """Stop waiting for a request and tell the client that it is no longer needed."""
        with self._lock:
            waiting = self._waiting.pop(request_id, None)
        if waiting is not None and tell:
            self.notify("$/cancel_request", {"requestId": request_id})

    def settle(self, message: dict[str, Any]) -> None:
        """Hand a response to whoever asked. Unknown and repeated ids are ignored."""
        request_id = message.get("id")
        if type(request_id) is not int:
            return
        with self._lock:
            waiting = self._waiting.pop(request_id, None)
        if waiting is not None:
            waiting(message.get("result"), message.get("error"))

    def respond(self, request_id: Any, result: Any) -> None:
        self._send({"id": request_id, "result": result})

    def respond_error(self, request_id: Any, error: RpcError) -> None:
        self._send({"id": request_id, "error": error.to_dict()})

    def close(self, timeout: float) -> None:
        """Write what is queued, for at most ``timeout`` seconds."""
        self._outgoing.put(None)
        self._writer.join(timeout)

    def _send(self, body: dict[str, Any]) -> None:
        # ASCII output keeps lone surrogates in file names from breaking the encoding.
        self._outgoing.put(json.dumps({"jsonrpc": "2.0", **body}, default=str).encode("ascii") + b"\n")

    def _write(self) -> None:
        while (data := self._outgoing.get()) is not None:
            view = memoryview(data)
            try:
                while view:
                    view = view[os.write(self._sink, view):]
            except OSError as exc:
                logger.info("the ACP client stopped reading: %s", exc)
                self._on_lost()
                return


__all__ = [
    "AUTH_REQUIRED",
    "CANCELLED",
    "INTERNAL_ERROR",
    "INVALID_PARAMS",
    "INVALID_REQUEST",
    "METHOD_NOT_FOUND",
    "NOT_FOUND",
    "PARSE_ERROR",
    "Connection",
    "RpcError",
    "claim_standard_streams",
]
