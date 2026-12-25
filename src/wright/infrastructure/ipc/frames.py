"""The message format on every kind of connection: one JSON object per frame."""

from __future__ import annotations

import json
from typing import Any

from ...domain.gateway.session_links import LinkError

# A snapshot of a long conversation is a few MB; nothing legitimate comes near this.
MAX_FRAME_BYTES = 64 * 1024 * 1024


def encode(message: dict[str, Any]) -> bytes:
    data = json.dumps(message, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")
    if len(data) > MAX_FRAME_BYTES:
        raise LinkError(f"message of {len(data)} bytes is too large to send to another Wright process")
    return data


def decode(data: bytes) -> dict[str, Any]:
    try:
        message = json.loads(data)
    except ValueError as exc:
        raise LinkError("the other Wright process sent something unreadable") from exc
    if not isinstance(message, dict):
        raise LinkError("the other Wright process sent something unreadable")
    return message


__all__ = ["MAX_FRAME_BYTES", "decode", "encode"]
