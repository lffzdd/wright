"""Records from the default microphone, as 16 kHz mono WAV."""

from __future__ import annotations

import io
import shutil
import subprocess
import sys
import threading
import wave
from array import array
from collections.abc import Mapping
from typing import Any

from ...common.errors import coded
from ...core.lazy_import import lazy_module
from ...domain.gateway.microphone import MicrophoneError, Recording
from ...domain.model.voice import MAX_SECONDS
from .host import person_environment

sounddevice: Any = lazy_module("sounddevice")

_RATE = 16_000
_FULL = _RATE * 2 * MAX_SECONDS
# A voice at a normal distance peaks around a third of full scale.
_LOUD = 12_000


class _Recorded:
    """Collects samples; the parts below say where they come from."""

    def __init__(self) -> None:
        self.level = 0.0
        self.heard = False
        self.over = False
        self._data = bytearray()
        self._lock = threading.Lock()

    @property
    def seconds(self) -> float:
        return len(self._data) / (_RATE * 2)

    def add(self, block: bytes) -> None:
        samples = array("h", block[: len(block) // 2 * 2])
        peak = max(max(samples), -min(samples)) if samples else 0
        with self._lock:
            if self.over:
                return
            self._data += samples.tobytes()
            self.level = min(1.0, peak / _LOUD)
            self.heard = self.heard or peak > 0
            self.over = len(self._data) >= _FULL

    def wav(self) -> bytes:
        target = io.BytesIO()
        with self._lock:
            data = bytes(self._data[:_FULL])
        with wave.open(target, "wb") as file:
            file.setparams((1, 2, _RATE, 0, "NONE", ""))
            file.writeframes(data)
        return target.getvalue()


class _DeviceRecording(_Recorded):
    """Through PortAudio, which comes with sounddevice on macOS and Windows."""

    def __init__(self) -> None:
        super().__init__()
        self._closed = False
        self._stream = sounddevice.RawInputStream(
            samplerate=_RATE, channels=1, dtype="int16", callback=lambda block, *_: self.add(bytes(block)),
            finished_callback=self._ended,
        )
        try:
            self._stream.start()
        except Exception:
            self._stream.close()
            raise

    def _ended(self) -> None:
        self.over = True

    def cancel(self) -> None:
        if not self._closed:
            self._closed = True
            self._stream.close(ignore_errors=True)

    def stop(self) -> bytes:
        self.cancel()
        return self.wav()


class _ProgramRecording(_Recorded):
    """Through ``arecord``, for a Linux without PortAudio."""

    def __init__(self, program: str) -> None:
        super().__init__()
        self._process = subprocess.Popen(
            [program, "-q", "-t", "raw", "-f", "S16_LE", "-c", "1", "-r", str(_RATE)],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        self._reader = threading.Thread(target=self._read, name="wright-microphone", daemon=True)
        self._reader.start()
        try:  # without a device it ends at once
            self._process.wait(0.2)
        except subprocess.TimeoutExpired:
            return
        self.cancel()
        raise coded(MicrophoneError("No microphone was found"), "error.voice_no_microphone")

    def _read(self) -> None:
        assert self._process.stdout is not None
        half = b""  # of a sample
        while block := self._process.stdout.read1(_RATE // 5):  # type: ignore[attr-defined]
            block = half + block
            half = block[len(block) // 2 * 2:]
            self.add(block)
        self.over = True

    def cancel(self) -> None:
        if self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(2)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait()
        self._reader.join(2)
        if self._process.stdout is not None and not self._reader.is_alive():
            self._process.stdout.close()

    def stop(self) -> bytes:
        self.cancel()
        return self.wav()


def open_microphone(environment: Mapping[str, str] | None = None) -> Recording:
    """Start to record. Raises MicrophoneError when this computer cannot, or is not the one in front of the person."""
    environment = person_environment() if environment is None else environment
    if environment.get("SSH_CONNECTION") or environment.get("SSH_TTY"):
        raise coded(MicrophoneError("The microphone of the computer in front of you is not reachable over SSH"), "error.voice_remote")
    try:
        errors: type[Exception] = sounddevice.PortAudioError
    except (OSError, ImportError) as exc:  # PortAudio is not installed
        program = shutil.which("arecord") if sys.platform.startswith("linux") else None
        if program is None:
            raise coded(MicrophoneError("Install PortAudio or arecord to record"), "error.voice_no_recorder") from exc
        return _ProgramRecording(program)
    try:
        return _DeviceRecording()
    except (errors, ValueError) as exc:  # ValueError: there is no input device
        raise coded(MicrophoneError(f"No microphone was found: {exc}"), "error.voice_no_microphone") from exc


__all__ = ["open_microphone"]
