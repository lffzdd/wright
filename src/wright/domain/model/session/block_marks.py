"""Which blocks a conversation went on with, kept on the person's messages.

A message says it when it differs from the one before, so a rewind takes the record back with the
message, and what was put on then stays told when the blocks change again. The model does not get it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

BLOCKS_KEY = "blocks"


def block_mark(
    messages: Sequence[Mapping[str, Any]], on: Iterable[str], work: Mapping[str, Any] | None, *, added: bool = False,
) -> dict[str, Any] | None:
    """What the next message says about the blocks; None when nothing is new.

    ``added``: the message only says that a suggested block was put on, so nobody typed it.
    """
    now = list(dict.fromkeys(on))
    work_id, name = str((work or {}).get("id") or ""), str((work or {}).get("name") or "")
    said = {"said": True} if added else {}
    before = next((mark for message in reversed(messages) if isinstance(mark := message.get(BLOCKS_KEY), dict)), None)
    if before is None:
        return {"on": now, "work": work_id, **said}
    known = [item for item in before.get("on") or () if isinstance(item, str)]
    change: dict[str, Any] = {
        "added": [item for item in now if item not in known], "removed": [item for item in known if item not in now],
    }
    if before.get("work", "") != work_id:
        change["work_name"] = name
    change = {key: value for key, value in change.items() if value or key == "work_name"}
    return {"on": now, "work": work_id, **change, **said} if change or said else None


__all__ = ["BLOCKS_KEY", "block_mark"]
