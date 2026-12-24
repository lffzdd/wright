"""JSON-RPC with one language server over its stdin and stdout."""

from __future__ import annotations

import json
import queue
import threading
import time
from collections.abc import Callable
from typing import Any, BinaryIO

from ...core.logger import get_logger

logger = get_logger(__name__)

_MAX_MESSAGE = 64 * 1024 * 1024


class ServerGone(RuntimeError):
    """The server has ended, or does not speak the protocol."""


class RequestRefused(ServerGone):
    """The server answered with an error. It goes on running."""


class Connection:
    """Messages go out through a thread of their own, so a server that stops reading blocks nobody."""

    def __init__(
        self, incoming: BinaryIO, outgoing: BinaryIO, *,
        on_notification: Callable[[str, dict[str, Any]], None],
        on_request: Callable[[str, Any], Any],
        on_end: Callable[[], None],
    ) -> None:
        self._incoming, self._outgoing = incoming, outgoing
        self._on_notification, self._on_request, self._on_end = on_notification, on_request, on_end
        self._messages: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self._answers: dict[int, queue.Queue[dict[str, Any] | None]] = {}
        self._lock = threading.Lock()
        self._last_id = 0
        self._ended = False
        for target, name in ((self._read, "reader"), (self._write, "writer")):
            threading.Thread(target=target, name=f"wright-language-{name}", daemon=True).start()

    def notify(self, method: str, params: Any) -> None:
        self._messages.put({"jsonrpc": "2.0", "method": method, "params": params})

    def request(
        self, method: str, params: Any, *, timeout: float, cancelled: Callable[[], bool] = lambda: False,
    ) -> Any:
        """The answer. Raises ServerGone, or TimeoutError when none came in time or nobody waits for it any more."""
        answer: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=1)
        with self._lock:
            if self._ended:
                raise ServerGone(method)
            self._last_id += 1
            number = self._last_id
            self._answers[number] = answer
        self._messages.put({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
        try:
            message = self._wait(answer, timeout, cancelled)
        except queue.Empty:
            self.notify("$/cancelRequest", {"id": number})
            raise TimeoutError(method) from None
        finally:
            with self._lock:
                self._answers.pop(number, None)
        if message is None:
            raise ServerGone(method)
        if "error" in message:
            raise RequestRefused(f"{method}: {message['error']}")
        return message.get("result")

    @staticmethod
    def _wait(answer: queue.Queue[dict[str, Any] | None], timeout: float, cancelled: Callable[[], bool]) -> dict[str, Any] | None:
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            try:
                return answer.get(timeout=max(min(left, 0.2), 0))
            except queue.Empty:
                if left <= 0.2 or cancelled():
                    raise

    def close(self) -> None:
        self._messages.put(None)

    def _write(self) -> None:
        try:
            while (message := self._messages.get()) is not None:
                body = json.dumps(message).encode()
                self._outgoing.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
                self._outgoing.flush()
        except (OSError, ValueError):
            pass  # the reader notices that the server is gone
        finally:
            try:
                self._outgoing.close()
            except OSError:
                pass

    def _read(self) -> None:
        try:
            while (message := self._next()) is not None:
                self._handle(message)
        except (OSError, ValueError, TypeError) as exc:
            logger.info("language server connection lost: %s", exc)
        finally:
            with self._lock:
                self._ended = True
                waiting = list(self._answers.values())
            for answer in waiting:
                answer.put(None)
            self._on_end()

    def _next(self) -> dict[str, Any] | None:
        length = 0
        while line := self._incoming.readline(65_536):
            if not line.strip():
                break
            name, _, value = line.partition(b":")
            if name.strip().lower() == b"content-length":
                length = int(value)
        else:
            return None
        if not 0 < length <= _MAX_MESSAGE:
            raise ValueError(f"unusable message length {length}")
        body = self._incoming.read(length)
        if len(body) < length:
            return None
        message = json.loads(body)
        if not isinstance(message, dict):
            raise TypeError("unusable message")
        return message

    def _handle(self, message: dict[str, Any]) -> None:
        method, number = message.get("method"), message.get("id")
        if method is None:
            with self._lock:
                answer = self._answers.pop(number, None) if isinstance(number, int) else None
            if answer is not None:
                answer.put(message)
            return
        try:
            result = None
            if number is None:
                self._on_notification(str(method), message.get("params") or {})
            else:
                result = self._on_request(str(method), message.get("params"))
        except Exception:  # one odd message must not end the connection
            logger.warning("language server message %s not handled", method, exc_info=True)
        if number is not None:
            self._messages.put({"jsonrpc": "2.0", "id": number, "result": result})
