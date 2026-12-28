"""A phone in Python, as the page in the browser does it."""

from __future__ import annotations

import json
from typing import Any

from websockets.sync.client import connect

from wright.core import noise
from wright.infrastructure.persistence.remote_store import decoded
from wright.infrastructure.remote.bridge import PROTOCOL
from wright.infrastructure.remote.frames import Kind, frame, parse


class Refused(Exception):
    pass


class Phone:
    """``address`` is what the code on the screen says."""

    def __init__(self, address: str, *, name: str = "My phone", key: bytes | None = None) -> None:
        page, _, fragment = address.partition("#")
        asked = dict(part.split("=", 1) for part in fragment.split("&"))
        self.page, self.computer, self.secret = page, decoded(asked["k"]), asked.get("i", "")
        self.channel = page.rstrip("/").rsplit("/", 1)[1]
        self.key, self.name = key or noise.new_key(), name
        self.line: Any = None
        self._number = 0

    def connect(self, *, invitation: bool = True) -> dict[str, Any]:
        relay = self.page.split("/c/")[0]
        self.line = connect(
            f"{relay.replace('http', 'ws', 1)}/relay/phone/{self.channel}", origin=relay, proxy=None, max_size=None,  # type: ignore[arg-type]
        ).__enter__()
        shake = noise.Initiator(self.key, self.computer, PROTOCOL + self.channel.encode())
        self.hello = shake.hello(json.dumps({"name": self.name, "invitation": self.secret if invitation else ""}).encode())
        self.line.send(self.hello)
        payload, self._send, self._receive = shake.finish(self.line.recv(10))
        answer = json.loads(payload)
        if "refused" in answer:
            raise Refused(answer["refused"])
        self.say(Kind.CONTROL, 0, {"visible": True})
        assert "paired" in json.loads(self.hear()[2])
        return answer

    def say(self, kind: Kind, number: int, body: Any = b"") -> None:
        self.line.send(self._send.seal(frame(kind, number, body if isinstance(body, bytes) else json.dumps(body).encode())))

    def hear(self) -> tuple[Kind, int, bytes]:
        return parse(self._receive.open(self.line.recv(10)))

    def control(self, **asked: Any) -> dict[str, Any]:
        self.say(Kind.CONTROL, 0, asked)
        kind, _, body = self.hear()
        assert kind is Kind.CONTROL
        return json.loads(body)

    def open(self, asked: dict[str, Any]) -> int:
        self._number += 1
        self.say(Kind.OPEN, self._number, asked)
        return self._number

    def request(self, method: str, path: str, body: bytes = b"", kind: str = "application/json") -> tuple[int, bytes]:
        number = self.open({"method": method, "path": path, "type": kind})
        if method != "GET":
            for start in range(0, len(body), 30000):
                self.say(Kind.DATA, number, body[start:start + 30000])
            self.say(Kind.END, number)
        status, said = 0, b""
        while True:
            kind_, which, part = self.hear()
            assert which == number
            if kind_ is Kind.HEAD:
                status = json.loads(part)["status"]
            elif kind_ is Kind.DATA:
                said += part
            else:
                return status, said

    def close(self) -> None:
        if self.line is not None:
            self.line.close()
