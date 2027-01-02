"""A question whether to put an offered block on, in the words of the interface."""

from __future__ import annotations

from typing import Any

from ...application.session_runtime.interaction import ADD, SKIP
from ..i18n import t

_LABELS = {ADD: "offer.add", SKIP: "offer.skip"}


def worded(payload: dict[str, Any]) -> dict[str, Any]:
    """The question as it is shown. Any other question stays as the agent asked it."""
    blocks = payload.get("blocks")
    if not blocks:
        return payload
    names = " · ".join(t(f"block.{block}") for block in blocks)
    return {**payload, "question": t("offer.question", names=names), "options": [t(_LABELS[ADD]), t(_LABELS[SKIP])]}


def meant(payload: dict[str, Any], answer: Any) -> Any:
    """What an answer to ``worded`` says."""
    if not payload.get("blocks"):
        return answer
    return next((choice for choice, label in _LABELS.items() if answer == t(label)), answer)


__all__ = ["meant", "worded"]
