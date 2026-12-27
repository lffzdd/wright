"""Fetch a web page or an online document that the person added to the knowledge base."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

from ...common.errors import coded
from ...core.html_text import html_to_text
from ...core.lazy_import import lazy_module
from ...domain.model.knowledge import KnowledgeError
from ..runtime.network import ensure_public_destination
from .html_file import decode_html

httpx = lazy_module("httpx")

MAX_PAGE_BYTES = 30_000_000
_MAX_REDIRECTS = 5
_SUFFIXES = {
    "text/html": ".html", "application/xhtml+xml": ".html", "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
}


@dataclass(frozen=True)
class FetchedPage:
    url: str
    title: str
    # The file type it is read as.
    suffix: str
    data: bytes


def page_address(url: str) -> str:
    """The address as it is stored: with a scheme, without the part after ``#``."""
    text = url.strip()
    if text and "://" not in text:
        text = f"https://{text}"
    parts = urlsplit(text)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise coded(KnowledgeError(f"{url!r} is not a web address"), "error.knowledge_address", address=url)
    return parts._replace(fragment="").geturl()


def fetch_page(url: str, *, transport=None) -> FetchedPage:
    try:
        with httpx.Client(timeout=30, follow_redirects=False, transport=transport) as client:
            content_type, data, final = _get(client, page_address(url))
    except httpx.HTTPStatusError as exc:
        reason = f"HTTP {exc.response.status_code}"
        raise coded(KnowledgeError(f"{url}: {reason}"), "error.knowledge_fetch", address=url, reason=reason) from exc
    except (httpx.HTTPError, httpx.InvalidURL, PermissionError) as exc:
        reason = str(exc) or type(exc).__name__
        raise coded(KnowledgeError(f"{url}: {reason}"), "error.knowledge_fetch", address=url, reason=reason) from exc
    suffix = _SUFFIXES.get(content_type)
    title = unquote(urlsplit(final).path.rstrip("/").rpartition("/")[2])
    if suffix == ".html":
        page_title, text = html_to_text(decode_html(data))
        if not text:
            # Such as a page that a script fills in.
            raise coded(KnowledgeError(f"{url} has no text"), "error.knowledge_page_empty", address=url)
        title = page_title or title
    elif suffix is None:
        if b"\x00" in data[:8_192]:
            raise coded(KnowledgeError(f"{url} is {content_type}"), "error.knowledge_page_type", address=url, type=content_type)
        suffix = ".md" if urlsplit(final).path.endswith((".md", ".markdown")) else ".txt"
    return FetchedPage(page_address(url), " ".join(title.split())[:200], suffix, data)


def _get(client, url: str) -> tuple[str, bytes, str]:
    first_host = httpx.URL(url).host
    for _ in range(_MAX_REDIRECTS + 1):
        target = httpx.URL(url)
        # The person may name a server on their own network; a site may not send Wright there.
        if target.host != first_host:
            ensure_public_destination(target.host, target.port or (443 if target.scheme == "https" else 80))
        with client.stream("GET", url, headers={"User-Agent": "Mozilla/5.0 (compatible; Wright)"}) as response:
            if response.is_redirect:
                url = page_address(str(target.join(response.headers["location"])))
                continue
            response.raise_for_status()
            data = bytearray()
            for piece in response.iter_bytes():
                data += piece
                if len(data) > MAX_PAGE_BYTES:
                    raise coded(KnowledgeError(f"{url} is too large"), "error.knowledge_too_large", name=url)
            content_type = response.headers.get("content-type", "")
            named = re.search(r"charset=[\"']?([\w-]+)", content_type, re.IGNORECASE)
            kind = content_type.partition(";")[0].strip().lower()
            if named and kind.startswith("text/") and named[1].lower() not in ("utf-8", "utf8"):
                try:
                    return kind, bytes(data).decode(named[1], errors="replace").encode("utf-8"), url
                except LookupError:
                    pass
            return kind, bytes(data), url
    raise coded(KnowledgeError(f"{url}: too many redirects"), "error.knowledge_fetch", address=url, reason="too many redirects")


__all__ = ["MAX_PAGE_BYTES", "FetchedPage", "fetch_page", "page_address"]
