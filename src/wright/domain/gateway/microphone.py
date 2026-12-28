"""What a terminal needs from the microphone of this computer."""

from __future__ import annotations

from typing import Protocol


class MicrophoneError(RuntimeError):
    """This computer cannot record; the text says why."""


class Recording(Protocol):
    """A recording that runs from the moment it is made."""

    # How loud it is now, from 0 to 1.
    level: float
    # Seconds recorded so far.
    seconds: float
    # Whether anything but complete silence came in. A system that denies the microphone delivers just that.
    heard: bool
    # It ended by itself: it is as long as it may be, or the microphone is gone.
    over: bool

    def stop(self) -> bytes:
        """End it and return it as WAV."""

    def cancel(self) -> None:
        """End it and forget it. Does nothing to one that has ended."""


__all__ = ["MicrophoneError", "Recording"]
