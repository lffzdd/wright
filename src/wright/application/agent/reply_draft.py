"""Saving a reply while it arrives, at a bounded rate."""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence

from ...core.logger import get_logger

logger = get_logger(__name__)

SAVE_SECONDS = 1.0
# On a slow disk saving waits longer, so that it takes at most a twentieth of the time.
_REST_FACTOR = 20


class ReplyDraft:
    """Hands the text so far to ``save``: at once, then about every second while it grows."""

    def __init__(self, save: Callable[[str], None] | None) -> None:
        self._save = save
        self.begin()

    def begin(self) -> None:
        self._pieces = 0
        self._next = 0.0

    def keep(self, pieces: Sequence[str]) -> None:
        if self._save is None or len(pieces) == self._pieces:
            return
        started = time.monotonic()
        if started < self._next:
            return
        try:
            text = "".join(pieces)
            if text.strip():
                self._save(text)
        except Exception as exc:
            # The checkpoint reports a full disk; the reply itself goes on, and the next save may work.
            logger.debug("unfinished reply not saved: %s", exc)
        else:
            self._pieces = len(pieces)
        ended = time.monotonic()
        self._next = ended + max(SAVE_SECONDS, _REST_FACTOR * (ended - started))
