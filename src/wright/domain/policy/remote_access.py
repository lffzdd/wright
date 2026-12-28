"""What a paired phone may ask of the console: the conversations and what belongs to them.

Left out is what changes the computer itself: its shells, settings, keys, plugins, and trust in a project's own
programs. Whatever is not listed is refused, so a new route stays closed until it is added here.
"""

from __future__ import annotations

import re
from urllib.parse import unquote, urlsplit

_SESSION = r"/sessions/[^/]+"
_PROJECT = r"/workspaces/[^/]+"
_READ = re.compile(
    rf"(?:/(?:commands|health|preferences|project|references|sessions|settings|voice|workspaces)|/runs/[^/]+|{_SESSION}(?:/.+)?"
    rf"|{_PROJECT}/(?:settings|(?:changes|file|git|references|schedules|search|sessions|skills|tree)(?:/.+)?))"
)
_WRITE = re.compile(
    rf"(?:/sessions|/voice|/workspaces/select|{_SESSION}(?:/.+)?|{_PROJECT}/(?:sessions|schedules(?:/.+)?|runs/[^/]+/open))"
)
# On the computer's screen, or a decision about what may run there from now on.
_NOT_FROM_AFAR = re.compile(rf"{_SESSION}/(?:file/open|hooks/trust|mcp/.+/trust)")
_STREAM = re.compile(rf"{_SESSION}/stream")
_API = "/api/v1"


def _route(address: str) -> str | None:
    """The path as the console will read it, below its API."""
    parts = urlsplit(address)
    path = unquote(parts.path)
    if parts.scheme or parts.netloc or parts.fragment or not path.startswith(f"{_API}/"):
        return None
    if "\\" in path or any(part in {".", ".."} for part in path.split("/")) or any(ord(sign) < 32 for sign in path):
        return None
    return path[len(_API):]


def remote_request_allowed(method: str, address: str) -> bool:
    path = _route(address)
    if path is None:
        return False
    if method == "GET":
        return _READ.fullmatch(path) is not None
    if method not in {"POST", "PUT", "PATCH", "DELETE"} or _NOT_FROM_AFAR.fullmatch(path):
        return False
    return _WRITE.fullmatch(path) is not None


def remote_stream_allowed(address: str) -> bool:
    path = _route(address)
    return path is not None and _STREAM.fullmatch(path) is not None


__all__ = ["remote_request_allowed", "remote_stream_allowed"]
