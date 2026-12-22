"""Watch knowledge.paths with watchfiles: one thread per set of paths for the whole process.

Sessions come and go while the process lives, so each set of paths gets one
watcher thread, shared by every knowledge base that watches it. Subscribers
are held weakly; a knowledge base that is gone stops being called.
"""

from __future__ import annotations

import atexit
import threading
import weakref
from collections.abc import Callable, Sequence
from pathlib import Path

from ...core.lazy_import import lazy_module
from ...core.logger import get_logger

logger = get_logger(__name__)
# Loaded by the first watcher; without knowledge.paths there is none.
watchfiles = lazy_module("watchfiles")

_DEBOUNCE_MS = 400
_STOP = threading.Event()


class _SharedWatcher:
    def __init__(self, paths: tuple[Path, ...]) -> None:
        self.paths = paths
        self._subscribers: list[weakref.ReferenceType] = []
        self._lock = threading.Lock()
        self.alive = True
        self._thread = threading.Thread(target=self._run, name="wright-knowledge-watch", daemon=True)
        self._thread.start()

    def subscribe(self, on_change: Callable[[bool], None]) -> None:
        method = getattr(on_change, "__self__", None)
        reference = weakref.WeakMethod(on_change) if method is not None else weakref.ref(on_change)
        with self._lock:
            self._subscribers.append(reference)

    def _notify(self, stopped: bool) -> None:
        with self._lock:
            live = [(reference, reference()) for reference in self._subscribers]
            self._subscribers = [reference for reference, callback in live if callback is not None]
        for _reference, callback in live:
            if callback is not None:
                callback(stopped)

    def _run(self) -> None:
        try:
            for _changes in watchfiles.watch(*self.paths, debounce=_DEBOUNCE_MS, raise_interrupt=False, stop_event=_STOP):
                self._notify(False)
        except Exception as exc:  # a vanished folder or an OS watch limit ends watching, not the process
            logger.warning("knowledge watch stopped for %s: %s", ", ".join(map(str, self.paths)), exc)
        self.alive = False
        if not _STOP.is_set():
            self._notify(True)


_WATCHERS: dict[tuple[Path, ...], _SharedWatcher] = {}
_LOCK = threading.Lock()
_STOP = threading.Event()


@atexit.register
def _stop_watchers() -> None:
    # Let watchfiles return from native code before Python tears down daemon threads.
    with _LOCK:
        _STOP.set()
        watchers = list(_WATCHERS.values())
    for watcher in watchers:
        watcher._thread.join()


@atexit.register
def _stop_watchers() -> None:
    # Finalizing Python inside watchfiles' native wait can abort the process.
    with _LOCK:
        _STOP.set()
        watchers = list(_WATCHERS.values())
    for watcher in watchers:
        watcher._thread.join(timeout=2)


def watch_paths(paths: Sequence[Path], on_change: Callable[[bool], None]) -> bool:
    """``PathWatch`` over watchfiles; False when none of the paths exists or watching has stopped."""
    key = tuple(sorted({path.resolve() for path in paths if path.exists()}))
    if not key:
        return False
    with _LOCK:
        if _STOP.is_set():
            return False
        watcher = _WATCHERS.get(key)
        if watcher is None or not watcher.alive:
            watcher = _SharedWatcher(key)
            _WATCHERS[key] = watcher
    watcher.subscribe(on_change)
    return True


__all__ = ["watch_paths"]
