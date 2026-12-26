"""The images of a message, as live events and saved conversations show them."""

from __future__ import annotations

from contextlib import suppress
from typing import Any


def public_attachment(record: Any) -> dict[str, Any]:
    """Attachment fields a UI may show. Storage locations stay on the server."""

    data = record.to_dict() if hasattr(record, "to_dict") else dict(record)
    data.pop("storage_path", None)
    return data


def public_attachments(session: Any, attachment_ids: Any) -> list[dict[str, Any]]:
    """Those of a saved message. One the session no longer knows is left out: the rest can still be shown."""
    found = []
    for attachment_id in attachment_ids if isinstance(attachment_ids, list) else ():
        with suppress(ValueError):
            found += session.attachment_records([attachment_id])
    return [public_attachment(record) for record in found]


__all__ = ["public_attachment", "public_attachments"]
