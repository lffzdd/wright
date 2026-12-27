"""The rules a browser follows when a page asks a server of another origin (CORS), for requests passed on for it."""

from __future__ import annotations

from collections.abc import Mapping
from email.message import Message

_SIMPLE_METHODS = frozenset({"GET", "HEAD", "POST"})
_SIMPLE_TYPES = frozenset({"application/x-www-form-urlencoded", "multipart/form-data", "text/plain"})
# What a browser adds on its own, and what a page may set without asking.
_FREE = frozenset({
    "accept", "accept-encoding", "accept-language", "cache-control", "connection", "content-language", "content-length",
    "cookie", "dnt", "host", "origin", "pragma", "priority", "range", "referer", "save-data", "te",
    "transfer-encoding", "upgrade-insecure-requests", "user-agent",
})


def _own_headers(headers: Message) -> list[str]:
    """The names of the headers the page set itself, beyond the harmless ones."""
    names = {name.lower() for name in headers if not name.lower().startswith(("sec-", "proxy-"))} - _FREE
    if headers.get_content_type() in _SIMPLE_TYPES or headers.get("Content-Type") is None:
        names.discard("content-type")
    return sorted(names)


def needs_question(method: str, headers: Message) -> bool:
    """Whether a browser asks the server first, before it sends the request itself."""
    return method not in _SIMPLE_METHODS or bool(_own_headers(headers))


def question(method: str, headers: Message, origin: str) -> dict[str, str]:
    names = _own_headers(headers)
    asked = {"Origin": origin, "Access-Control-Request-Method": method}
    return {**asked, "Access-Control-Request-Headers": ",".join(names)} if names else asked


def allows(
    answer: Mapping[str, str] | Message, origin: str, method: str = "GET", headers: Message | None = None,
    *, cookies: bool = False,
) -> bool:
    """Whether the server's answer lets a page of ``origin`` read it, or send ``method`` with its headers."""
    def listed(name: str) -> set[str]:
        return {item.strip().lower() for item in (answer.get(name) or "").split(",")}

    allowed = (answer.get("Access-Control-Allow-Origin") or "").strip()
    if cookies:
        # A server that lets everyone read does not mean what it shows this user.
        if allowed != origin or (answer.get("Access-Control-Allow-Credentials") or "").strip() != "true":
            return False
    elif allowed not in {"*", origin}:
        return False
    if headers is None:
        return True
    methods, names = listed("Access-Control-Allow-Methods"), listed("Access-Control-Allow-Headers")
    if method not in _SIMPLE_METHODS and not methods & ({method.lower()} if cookies else {"*", method.lower()}):
        return False
    # "*" never covers Authorization, and nothing where cookies go along.
    return all(
        name in names or ("*" in names and not cookies and name != "authorization") for name in _own_headers(headers)
    )


__all__ = ["allows", "needs_question", "question"]
