"""The program that the browser starts for Wright's extension, and that Wright's sessions talk to.

The browser starts it (native messaging) when the extension asks for it, and
only for that extension. It passes messages between the extension and any number
of Wright processes, which find it through a file under ``connected_folder``. It
decides nothing itself. It ends when the browser closes its standard input.

    extension <- standard input and output -> this program <- unix socket -> Wright
"""

from __future__ import annotations

import json
import os
import struct
import sys
import threading
from itertools import count
from pathlib import Path
from typing import Any, BinaryIO

from ...core.json_file import replace_text
from ...core.paths import wright_home
from ...domain.gateway.session_links import Channel, LinkError
from ..ipc.unix import UnixListener, private_directory

# The browser ends the connection over a larger message from here.
_MAX_TO_BROWSER = 1024 * 1024
_LENGTH = struct.Struct("=I")


def connected_folder() -> Path:
    return wright_home() / "browser" / "connected"


class Host:
    def __init__(self, source: BinaryIO, target: BinaryIO) -> None:
        self._source, self._target = source, target
        self._writing = threading.Lock()
        self._clients: dict[int, Channel] = {}
        self._numbers = count(1)
        self._listener = UnixListener()
        self._notice = private_directory(connected_folder()) / f"{os.getpid()}.json"

    def run(self) -> None:
        threading.Thread(target=self._listener.serve, args=(self._joined,), daemon=True).start()
        try:
            while (message := self._read()) is not None:
                self._from_browser(message)
        finally:
            self._notice.unlink(missing_ok=True)
            self._listener.close()

    # The browser ------------------------------------------------------------

    def _read(self) -> dict[str, Any] | None:
        head = self._source.read(_LENGTH.size)
        if len(head) < _LENGTH.size:
            return None
        length = _LENGTH.unpack(head)[0]
        data = self._source.read(length)
        return json.loads(data) if len(data) == length else None

    def _to_browser(self, message: dict[str, Any]) -> bool:
        data = json.dumps(message).encode()
        if len(data) > _MAX_TO_BROWSER:
            return False
        with self._writing:
            self._target.write(_LENGTH.pack(len(data)) + data)
            self._target.flush()
        return True

    def _from_browser(self, message: dict[str, Any]) -> None:
        if "hello" in message:
            # Only now can a session use this browser.
            text = json.dumps({**message["hello"], "address": self._listener.address})
            replace_text(self._notice, text, mode=0o600)
            return
        client = self._clients.get(message.pop("client", 0))
        if client is not None:
            try:
                client.send(message)
            except LinkError:
                pass  # its own thread notices and says goodbye

    # Wright's sessions -------------------------------------------------------

    def _joined(self, channel: Channel) -> None:
        number = next(self._numbers)
        self._clients[number] = channel
        threading.Thread(target=self._serve, args=(number, channel), daemon=True).start()

    def _serve(self, number: int, channel: Channel) -> None:
        try:
            while True:
                message = channel.receive()
                request = {key: message[key] for key in ("id", "method", "params") if key in message}
                if not self._to_browser({**request, "client": number}):
                    channel.send({"id": message.get("id"), "error": "The message is too large for the browser"})
        except (LinkError, OSError):
            pass
        finally:
            self._clients.pop(number, None)
            channel.close()
            try:
                self._to_browser({"client": number, "gone": True})
            except OSError:
                pass


def main() -> None:
    source, target = sys.stdin.buffer, sys.stdout.buffer
    # Anything else on standard output would break the connection.
    sys.stdout = sys.stderr
    Host(source, target).run()


__all__ = ["connected_folder", "main"]
