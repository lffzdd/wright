"""What goes through the encrypted channel between a phone and the console: requests and event streams side by side.

One message is a kind, the number of the stream it belongs to, and a body. The page has the same in
``web/src/phone/link.ts``.
"""

from __future__ import annotations

from enum import IntEnum

from ...core.noise import MAX_PLAIN

HEAD = 5
# Small enough that an answer to a tap gets in between the parts of a picture.
CHUNK = min(32 * 1024, MAX_PLAIN - HEAD)


class Kind(IntEnum):
    # Of the phone: ``{"method", "path", "type"}``, or ``{"stream": path}`` for a stream of events.
    OPEN = 1
    # Of the console: ``{"status", "headers"}``; for a stream it is open now.
    HEAD = 2
    DATA = 3
    # The body is complete; in a stream, one event is.
    END = 4
    # Either side ends it early, or the stream is over: ``{"code"}``.
    CLOSE = 5
    # About the connection itself, stream 0.
    CONTROL = 6


def frame(kind: Kind, stream: int, body: bytes = b"") -> bytes:
    return bytes([kind]) + stream.to_bytes(4, "big") + body


def parse(message: bytes) -> tuple[Kind, int, bytes]:
    if len(message) < HEAD:
        raise ValueError("the message is too short")
    return Kind(message[0]), int.from_bytes(message[1:HEAD], "big"), message[HEAD:]


__all__ = ["CHUNK", "HEAD", "Kind", "frame", "parse"]
