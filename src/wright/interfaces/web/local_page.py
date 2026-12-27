"""Whether a page served on this machine can be shown inside the console.

A frame that stays empty does not say why: the browser hides that from the page around it.
"""

from __future__ import annotations

import http.client
import ssl
from collections.abc import Callable
from typing import Any, Literal
from urllib.parse import SplitResult, urljoin, urlsplit

from fastapi import APIRouter, HTTPException, Request

# The only hosts the console's Content-Security-Policy lets a frame show.
LOCAL_HOSTS = ("localhost", "127.0.0.1")
FRAME_SOURCES = " ".join(f"{scheme}://{host}:*" for host in LOCAL_HOSTS for scheme in ("http", "https"))

_TIMEOUT_SECONDS = 3.0
_REDIRECTS = 5

PageState = Literal["ok", "unreachable", "refused"]


def _local(url: str) -> SplitResult | None:
    try:
        parts = urlsplit(url)
        _ = parts.port
    except ValueError:
        return None
    return parts if parts.scheme in ("http", "https") and parts.hostname in LOCAL_HOSTS else None


def _may_frame(headers: http.client.HTTPMessage, console: str) -> bool:
    """Reads the two headers with which a page forbids being framed; the newer one wins."""
    policies = [
        directive.split()[1:]
        for value in headers.get_all("Content-Security-Policy") or []
        for policy in value.split(",") for directive in policy.split(";")
        if directive.split()[:1] and directive.split()[0].lower() == "frame-ancestors"
    ]
    if policies:
        parts = urlsplit(console)
        scheme = f"{parts.scheme}:"
        host = parts.hostname or ""
        origin = f"{parts.scheme}://{parts.netloc}"
        allowed = {"*", scheme, origin, parts.netloc, f"{parts.scheme}://{host}:*", f"{host}:*"}
        return all(allowed.intersection(sources) for sources in policies)
    return headers.get("X-Frame-Options") is None


def probe(url: str, console: str) -> PageState:
    """Asks for the page the way a frame would. A slow answer counts as an answer: the frame can wait."""
    for _ in range(_REDIRECTS):
        parts = _local(url)
        if parts is None:
            return "refused"
        connect = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        connection = connect(parts.hostname or "", parts.port, timeout=_TIMEOUT_SECONDS)
        try:
            connection.request("GET", (parts.path or "/") + (f"?{parts.query}" if parts.query else ""),
                               headers={"Accept": "text/html,*/*", "Sec-Fetch-Dest": "iframe"})
            response = connection.getresponse()
        except ssl.SSLError:
            return "refused"
        except TimeoutError:
            return "ok"
        except (OSError, http.client.HTTPException):
            return "unreachable"
        finally:
            connection.close()
        location = response.headers.get("Location")
        if not (300 <= response.status < 400 and location):
            return "ok" if _may_frame(response.headers, console) else "refused"
        url = urljoin(url, location)
    return "refused"


def create_local_page_router(require: Callable[[Request], None]) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.get("/local-page")
    def local_page(url: str, request: Request) -> dict[str, Any]:
        require(request)
        if _local(url) is None:
            raise HTTPException(status_code=400, detail="only pages on this machine can be shown")
        return {"state": probe(url, f"{request.url.scheme}://{request.url.netloc}")}

    return router
