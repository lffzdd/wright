"""Which models get the tools they look for in their provider's own form."""

from __future__ import annotations

from urllib.parse import urlparse

from .anthropic_adapter import takes_lookup as claude_takes_lookup
from .tool_lookup import CLIENT, REFERENCE, gpt_takes_lookup


def tool_lookup_way(base_url: str | None, model: str, transport: str) -> str:
    """How the provider loads tools that a search found, empty when it cannot.

    Only at the vendor's own address: a gateway that speaks the protocol may not know these fields.
    """
    host = urlparse(base_url or "").hostname or ""
    if transport == "responses" and (host == "openai.com" or host.endswith(".openai.com")):
        return CLIENT if gpt_takes_lookup(model) else ""
    if transport == "messages" and host == "api.anthropic.com":
        return REFERENCE if claude_takes_lookup(model) else ""
    return ""


__all__ = ["tool_lookup_way"]
