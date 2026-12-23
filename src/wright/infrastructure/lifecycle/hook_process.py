"""One running hook program, which may say on its first line that it goes on in the background."""

from __future__ import annotations

import json
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import IO

from ...domain.model.lifecycle import HookExecutionError
from ..publishing.process import Completed, stop_program

# A program the hook left running may hold the pipes open; the hook itself is done.
_PIPE_GRACE = 0.5


class HookProcess:
    def __init__(self, argv: list[str], *, env: dict[str, str], cwd: Path, stdin: str, timeout: float) -> None:
        self._name = Path(argv[0]).name
        self._timeout = timeout
        self._deadline = time.monotonic() + timeout
        self._out: list[bytes] = []
        self._err: list[bytes] = []
        self._detached = threading.Event()
        self._finished = threading.Event()
        # Either of the two above, so that waiting takes no longer than the hook.
        self._news = threading.Event()
        try:
            self._process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=subprocess.PIPE, start_new_session=True)
        except OSError as exc:
            raise HookExecutionError(f"{self._name} could not be started: {exc.strerror or 'unknown error'}") from exc
        assert self._process.stdin and self._process.stdout and self._process.stderr
        readers = [
            threading.Thread(target=self._read, args=(self._process.stdout, self._out, True), daemon=True),
            threading.Thread(target=self._read, args=(self._process.stderr, self._err, False), daemon=True),
        ]
        for thread in (*readers, threading.Thread(target=self._write, args=(self._process.stdin, stdin.encode()), daemon=True)):
            thread.start()
        threading.Thread(target=self._watch, args=(readers,), daemon=True).start()

    def wait(self, cancelled: Callable[[], bool], *, may_detach: bool = False) -> Completed | None:
        """The result, or nothing once the hook said that it goes on in the background."""
        while not self._finished.is_set():
            if may_detach and self._detached.is_set():
                return None
            if cancelled() or time.monotonic() > self._deadline:
                late = time.monotonic() > self._deadline
                stop_program(self._process)
                raise HookExecutionError(
                    f"hook ran longer than {self._timeout:g} seconds" if late else "hook was stopped before it finished",
                )
            (self._news if may_detach else self._finished).wait(0.05)
        out = b"".join(self._out)
        if self._detached.is_set():
            out = out.partition(b"\n")[2]
        return Completed(self._process.returncode, out.decode("utf-8", "replace"), b"".join(self._err).decode("utf-8", "replace"))

    def _read(self, pipe: IO[bytes], into: list[bytes], may_detach: bool) -> None:
        with pipe:
            for line in pipe:
                into.append(line)
                if may_detach and len(into) == 1:
                    self._notice_detaching(line)

    def _notice_detaching(self, line: bytes) -> None:
        try:
            said = json.loads(line)
        except ValueError:
            return
        if not isinstance(said, dict) or said.get("async") is not True:
            return
        limit = said.get("asyncTimeout")
        if isinstance(limit, (int, float)) and not isinstance(limit, bool) and limit > 0:
            self._timeout = limit / 1_000
        self._deadline = time.monotonic() + self._timeout
        self._detached.set()
        self._news.set()

    @staticmethod
    def _write(pipe: IO[bytes], data: bytes) -> None:
        try:
            with pipe:
                pipe.write(data)
        except OSError:
            pass  # A hook need not read what it is told.

    def _watch(self, readers: list[threading.Thread]) -> None:
        self._process.wait()
        until = time.monotonic() + _PIPE_GRACE
        for reader in readers:
            reader.join(max(0.0, until - time.monotonic()))
        self._finished.set()
        self._news.set()


__all__ = ["HookProcess"]
