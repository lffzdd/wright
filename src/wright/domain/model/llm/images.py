"""Conversations with pictures, for models that take text only."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from ....utils.token_counter import tool_image_references

NOT_SHOWN = "[Image not shown: this model takes text only. If the picture matters, tell the user to pick a model that sees images.]"


def _pictures(message: dict[str, Any]) -> bool:
    parts = message.get("parts")
    return isinstance(parts, list) and any(isinstance(part, dict) and part.get("type") == "image" for part in parts)


def has_images(messages: Sequence[dict[str, Any]]) -> bool:
    return any(_pictures(message) or tool_image_references(message) for message in messages)


def without_images(messages: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The same messages with a line of text where each picture was. The originals stay as they are."""
    shown = []
    for message in messages:
        if _pictures(message):
            message = {**message, "parts": [
                {"type": "text", "text": NOT_SHOWN} if isinstance(part, dict) and part.get("type") == "image" else part
                for part in message["parts"]
            ]}
        elif references := tool_image_references(message):
            result = json.loads(message["content"])
            result["artifacts"] = [item for item in result["artifacts"] if item not in references]
            result["images"] = NOT_SHOWN
            message = {**message, "content": json.dumps(result, ensure_ascii=False)}
        shown.append(message)
    return shown


__all__ = ["NOT_SHOWN", "has_images", "without_images"]
