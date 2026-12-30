"""Token estimation and counting utilities."""

from __future__ import annotations

import json

from ..common.constants import BYTES_PER_TOKEN, MESSAGE_OVERHEAD_TOKENS

__all__ = ["BYTES_PER_TOKEN", "IMAGE_TOKENS", "estimate_message_tokens", "estimate_tokens", "estimate_tools_tokens", "tool_image_references"]

# What a picture is taken to cost, whatever its size.
IMAGE_TOKENS = 1024


def estimate_tokens(text: str) -> int:
    """Roughly estimate token count from UTF-8 length, rounded up.

    Bytes rather than characters, so CJK text (three bytes, about one token, a
    character) is not counted at a quarter of its size. Non-empty text is at
    least one token.
    """
    if not text:
        return 0
    return -(-len(text.encode("utf-8", errors="replace")) // BYTES_PER_TOKEN)


def tool_image_references(message: dict) -> list[dict]:
    """Read managed image references from a native tool-result envelope."""
    if message.get("role") != "tool" or not isinstance(message.get("content"), str):
        return []
    try:
        result = json.loads(message["content"])
    except (ValueError, TypeError):
        return []
    refs = result.get("artifacts") if isinstance(result, dict) else None
    if not isinstance(refs, list):
        return []
    return [
        ref
        for ref in refs
        if isinstance(ref, dict) and str(ref.get("media_type", "")).startswith("image/")
    ]


def estimate_message_tokens(message: dict) -> int:
    """Estimate token count for a message including content, tool calls, and images.

    Every message adds a few tokens for its role and framing, so a short
    message is not counted as free.
    """
    content = message.get("content")
    count = MESSAGE_OVERHEAD_TOKENS + (estimate_tokens(content) if isinstance(content, str) else 0)
    if message.get("tool_calls"):
        count += estimate_tokens(json.dumps(message["tool_calls"], ensure_ascii=False))
    reasoning = message.get("reasoning_content")
    if isinstance(reasoning, str):
        count += estimate_tokens(reasoning)

    parts = message.get("parts")
    if isinstance(parts, list):
        count += IMAGE_TOKENS * sum(
            isinstance(part, dict) and part.get("type") == "image"
            for part in parts
        )
    count += IMAGE_TOKENS * len(tool_image_references(message))
    if message.get("tools_added"):
        count += estimate_tools_tokens(message["tools_added"])
    return count


def estimate_tools_tokens(tools: tuple[dict, ...] | list[dict]) -> int:
    """Estimate request schema input separately from history and actual usage."""
    # The model does not see those that are held back until it looks for them.
    seen = [tool for tool in tools if not tool.get("deferred")]
    return estimate_tokens(json.dumps(seen, ensure_ascii=False, sort_keys=True))
