"""Talking into the message of a terminal: one key, a line that shows it, and the words at the cursor."""

from __future__ import annotations

import asyncio
import sys
import time
from collections.abc import Callable
from pathlib import Path

from ..application.composition.voice import (
    chosen_speech_model,
    open_microphone,
    spoken_text,
)
from ..domain.gateway.microphone import Recording
from .i18n import error_text, t

# Terminals do not say when a key is let go. A held key repeats much faster than anyone presses it.
_REPEAT = 0.25
_LET_GO = 0.35
_TICK = 0.1
_BARS = "▁▂▃▄▅▆▇█"
_SHOWN_LEVELS = 12


class TalkKey:
    """Tells from the presses of one key whether it is held, let go, or was pressed a second time."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._again: float | None = None  # the first press after the one that began
        self._last = 0.0
        self.held = False

    def press(self) -> None:
        now = self._clock()
        if self._again is None:
            self._again = now
        elif now - self._last <= _REPEAT:
            self.held = True
        self._last = now

    @property
    def ended(self) -> bool:
        if self._again is None:
            return False
        return self._clock() - self._last > (_LET_GO if self.held else _REPEAT)


class Dictation:
    """One recording at a time. ``show`` gets the line to draw, and None when there is none."""

    def __init__(
        self, place: Callable[[], tuple[Path | None, Path | None]], *, show: Callable[[str | None], None],
        insert: Callable[[str], None], problem: Callable[[str], None],
    ) -> None:
        """``place`` gives the project and the directory worked in."""
        self._place, self._show, self._insert, self._problem = place, show, insert, problem
        self._key = TalkKey()
        self._finish = False
        self._task: asyncio.Task[None] | None = None
        self._kept = b""  # a recording that could not be sent
        self.active = False
        self.recording = False

    def press(self) -> None:
        """The key was pressed, or is held. Call it on the event loop."""
        if self.active:
            self._key.press()
        else:
            self._begin(b"")

    def again(self) -> bool:
        """Send the recording that could not be sent once more. False when there is none."""
        if self.active or not self._kept:
            return False
        self._begin(self._kept)
        return True

    def command(self, argument: str) -> None:
        """``/voice`` starts a recording, ``/voice retry`` sends the last one again."""
        if argument != "retry":
            self.press()
        elif not self.again():
            self._problem(t("voice.no_retry"))

    def finish(self) -> None:
        self._finish = True

    def cancel(self) -> None:
        if self._task is not None:
            self._task.cancel()

    def _begin(self, audio: bytes) -> None:
        self.active, self._finish, self._key, self._kept = True, False, TalkKey(), b""
        self._task = asyncio.get_running_loop().create_task(self._run(audio))
        # Also when it is cancelled before it has begun.
        self._task.add_done_callback(self._ended)

    def _ended(self, task: asyncio.Task[None]) -> None:
        self.active = self.recording = False
        self._show(None)
        if not task.cancelled() and task.exception() is not None:
            self._problem(str(task.exception()))

    async def _run(self, audio: bytes) -> None:
        project, workspace = self._place()
        try:
            model = await asyncio.to_thread(chosen_speech_model, project)
            audio = audio or await self._record(model.provider_name)
        except (RuntimeError, OSError) as exc:
            self._problem(error_text(exc))
            return
        if not audio:
            return
        self._show(t("voice.writing", provider=model.provider_name))
        try:
            text = await asyncio.to_thread(spoken_text, project, audio, workspace=workspace)
        except (RuntimeError, OSError) as exc:
            self._kept = audio
            self._problem(f"{error_text(exc)}\n{t('voice.kept')}")
            return
        if text:
            self._insert(text)
        else:
            self._problem(t("voice.nothing"))

    async def _record(self, provider: str) -> bytes:
        """The recording as WAV, or nothing when there is none worth sending."""
        opening = asyncio.ensure_future(asyncio.to_thread(open_microphone))
        try:
            microphone = await asyncio.shield(opening)
        except asyncio.CancelledError:
            # It opens in a thread that cannot be stopped, so it is closed once it is open.
            opening.add_done_callback(lambda done: None if done.cancelled() or done.exception() else done.result().cancel())
            raise
        self.recording = True
        levels = [0.0] * _SHOWN_LEVELS
        try:
            while not (self._finish or self._key.ended or microphone.over):
                levels = [*levels[1:], microphone.level]
                self._show(self._line(microphone, levels, provider))
                await asyncio.sleep(_TICK)
            audio = await asyncio.to_thread(microphone.stop)
        finally:
            self.recording = False
            microphone.cancel()
        if not microphone.heard:
            self._problem(t("voice.silent_macos" if sys.platform == "darwin" else "voice.nothing"))
            return b""
        return audio

    def _line(self, microphone: Recording, levels: list[float], provider: str) -> str:
        bars = "".join(_BARS[min(len(_BARS) - 1, int(level * len(_BARS)))] for level in levels)
        minutes, seconds = divmod(int(microphone.seconds), 60)
        keys = t("voice.let_go" if self._key.held else "voice.press_again", provider=provider)
        return f"● {bars} {minutes}:{seconds:02}  │  {keys}"


__all__ = ["Dictation", "TalkKey"]
