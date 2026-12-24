"""The one place the console writes to while a line can be typed.

prompt_toolkit redraws the line being typed and believes that nobody else moves the cursor. So
everything else goes through here: finished text is put above the line, and what is still changing
is drawn as a part of it.
"""

from __future__ import annotations

import asyncio
import contextvars
import sys
import threading
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, Protocol

from prompt_toolkit.application import get_app, get_app_session, run_in_terminal
from prompt_toolkit.formatted_text import ANSI, AnyFormattedText, merge_formatted_text

_REDRAW_SECONDS = 0.1


class Preview(Protocol):
    """What is still changing."""

    @property
    def moving(self) -> bool: ...

    def draw(self, width: int, height: int) -> str:
        """Lines with their escape codes, each ended, or nothing."""


class Screen:
    """File-like, for Rich."""

    def __init__(self, preview: Preview | None = None) -> None:
        self._preview = preview
        self._lock = threading.Lock()
        self._waiting: deque[str] = deque()
        self._app: Any = None
        self._context: contextvars.Context | None = None

    # ----- the file

    @property
    def encoding(self) -> str:
        return getattr(sys.stdout, "encoding", None) or "utf-8"

    def isatty(self) -> bool:
        return True

    def flush(self) -> None:
        """Every write is flushed."""

    def write(self, text: str) -> int:
        """Never waits for the line, whose thread may be waiting for the caller."""
        self._waiting.append(text)
        with self._lock:
            app, context = self._app, self._context
            if app is None:
                self._write_waiting(get_app_session().output)
                return len(text)
        try:
            app.loop.call_soon_threadsafe(self._write_above, app, context=context)
        except (AttributeError, RuntimeError):
            pass  # the line was just left; ``line`` writes what waits
        return len(text)

    def _write_above(self, app: Any) -> None:
        if self._waiting:
            run_in_terminal(lambda: self._write_waiting(app.output))

    def _write_waiting(self, output: Any) -> None:
        texts = []
        while self._waiting:
            texts.append(self._waiting.popleft())
        if texts:
            output.enable_autowrap()
            output.write_raw("".join(texts))
            output.flush()

    # ----- the line

    @contextmanager
    def line(self) -> Iterator[Callable[[], None]]:
        """Around one prompt, which calls what it gets here (``pre_run``) before it is drawn."""

        def begun() -> None:
            app = get_app()
            with self._lock:
                self._app, self._context = app, contextvars.copy_context()
            if self._preview is not None:
                app.create_background_task(self._redraw(app, self._preview))

        try:
            yield begun
        finally:
            with self._lock:
                self._app = self._context = None
                if self._waiting:
                    self._write_waiting(get_app_session().output)

    async def _redraw(self, app: Any, preview: Preview) -> None:
        moved = False
        while True:
            await asyncio.sleep(_REDRAW_SECONDS)
            moving = preview.moving
            if moving or moved:
                app.invalidate()
            moved = moving

    def above(self, label: AnyFormattedText) -> Callable[[], AnyFormattedText]:
        """The prompt's text: what is still changing, and ``label`` below it."""

        def text() -> AnyFormattedText:
            if self._preview is None:
                return label
            size = get_app().output.get_size()
            return merge_formatted_text([ANSI(self._preview.draw(size.columns, size.rows)), label])()

        return text


__all__ = ["Preview", "Screen"]
