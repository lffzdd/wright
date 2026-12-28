"""Whether a page served on this machine answers, and the address a frame shows it at (``page_proxy.py``).

A frame that stays empty does not say why: the browser hides that from the page around it.
"""

from __future__ import annotations

import http.client
from collections.abc import Callable
from typing import Any, Literal
from urllib.parse import SplitResult, urljoin, urlsplit, urlunsplit

from fastapi import APIRouter, HTTPException, Request

from .page_proxy import LOCAL_HOSTS, PageProxies, connect, local_origin

# The hosts of the pages it shows. Their proxies have the same names, the only ones the console's Content-Security-Policy lets a frame show.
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


def probe(url: str) -> PageState:
    """Asks for the page the way a frame would. A slow answer counts as an answer: the frame can wait."""
    for _ in range(_REDIRECTS):
        parts = _local(url)
        if parts is None:
            return "refused"
        connection = connect(parts.scheme, parts.netloc, _TIMEOUT_SECONDS)
        try:
            connection.request("GET", (parts.path or "/") + (f"?{parts.query}" if parts.query else ""),
                               headers={"Accept": "text/html,*/*", "Sec-Fetch-Dest": "iframe"})
            response = connection.getresponse()
        except TimeoutError:
            return "ok"
        except (OSError, http.client.HTTPException):
            return "unreachable"
        finally:
            connection.close()
        location = response.headers.get("Location")
        if not (300 <= response.status < 400 and location):
            return "ok"
        url = urljoin(url, location)
    return "refused"


def create_local_page_router(require: Callable[[Request], None], proxies: PageProxies) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.get("/local-page")
    def local_page(url: str, request: Request) -> dict[str, Any]:
        require(request)
        origin = local_origin(url)
        if origin is None:
            raise HTTPException(status_code=400, detail="only pages on this machine can be shown")
        state = probe(url)
        if state != "ok":
            return {"state": state}
        proxies.shown_by(f"{request.url.scheme}://{request.url.netloc}")
        base = proxies.base(origin, request.url.hostname or "127.0.0.1")
        parts = urlsplit(url)
        # Without a proxy the page is still shown, only that nothing on it can be pointed at.
        return {"state": state, "frame": base and urlunsplit((*urlsplit(base)[:2], parts.path or "/", *parts[3:]))}

    return router
