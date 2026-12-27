"""Indexing in the background, with its progress, for a page that shows it."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, replace

from ...core.logger import get_logger

logger = get_logger(__name__)
Work = Callable[[Callable[[int, int], None]], object]


@dataclass(frozen=True)
class JobView:
    running: bool = False
    done: int = 0
    total: int = 0
    error: str = ""


class IndexJobs:
    """At most one job per index. One asked for meanwhile runs after it, since the sources may have changed."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._views: dict[str, JobView] = {}
        self._next: dict[str, Work] = {}

    def view(self, index: str) -> JobView:
        with self._lock:
            return self._views.get(index, JobView())

    def start(self, index: str, work: Work) -> None:
        with self._lock:
            if self._views.get(index, JobView()).running:
                self._next[index] = work
                return
            self._views[index] = JobView(running=True)
        threading.Thread(target=self._run, args=(index, work), name="wright-knowledge-index", daemon=True).start()

    def _run(self, index: str, work: Work) -> None:
        def progress(done: int, total: int) -> None:
            with self._lock:
                self._views[index] = replace(self._views[index], done=done, total=total)

        following: Work | None = work
        while following is not None:
            error = ""
            try:
                following(progress)
            except Exception as exc:  # shown on the page; the next search tries again
                logger.warning("knowledge indexing failed: %s", exc)
                error = str(exc) or type(exc).__name__
            with self._lock:
                following = self._next.pop(index, None)
                self._views[index] = JobView(running=following is not None, error=error)


__all__ = ["IndexJobs", "JobView"]
