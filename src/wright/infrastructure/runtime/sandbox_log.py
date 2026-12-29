"""What the macOS sandbox refused, read from the system log.

A program often says little about a refusal, or nothing. macOS logs each one
with the program and the path, and adds the message of the rule that decided.
Each command's rules carry a mark of its own, which tells its refusals from
all others. Reading the log needs an administrator's account; without one, or
before the reader has started, there is simply nothing to tell.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import threading
import time
from collections import OrderedDict
from uuid import uuid4

from .orphan_guard import orphan_guard

logger = logging.getLogger(__name__)

_REFUSAL = re.compile(r"Sandbox: (?P<program>.+?)\(\d+\) deny\(\d+\) (?P<operation>[\w*-]+) (?P<target>.+)")
_COMMANDS_KEPT = 256
_REFUSALS_KEPT = 20
# An entry arrives a few milliseconds after the program was refused.
_ARRIVES_SECONDS = 0.05


class SandboxLog:
    """One reader for all commands of this process, started with the first one."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._session = uuid4().hex[:12]
        self._count = 0
        self._reader: subprocess.Popen | None = None
        self._failed = False
        self._found: OrderedDict[str, list[dict[str, str]]] = OrderedDict()

    def mark(self) -> str:
        """The message for the rules of one command."""
        with self._lock:
            self._count += 1
            mark = f"wright-{self._count}-{self._session}"
            self._found[mark] = []
            while len(self._found) > _COMMANDS_KEPT:
                self._found.popitem(last=False)
            self._start()
            return mark

    def refusals(self, mark: str) -> list[dict[str, str]]:
        """The refusals of one command, each once: ``program``, ``operation`` and ``target``."""
        deadline = time.monotonic() + _ARRIVES_SECONDS
        while True:
            with self._lock:
                found = list(self._found.get(mark, ()))
                listening = self._reader is not None and self._reader.poll() is None
            if found or not listening or time.monotonic() >= deadline:
                return found
            time.sleep(0.005)

    def _start(self) -> None:
        if self._failed or (self._reader is not None and self._reader.poll() is None):
            return
        if self._reader is not None:
            # It ended by itself, as it does for an account that may not read the log.
            self._failed = True
            return
        try:
            self._reader = subprocess.Popen(
                ["/usr/bin/log", "stream", "--style", "ndjson", "--predicate", f'eventMessage ENDSWITH "-{self._session}"'],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd="/", start_new_session=True,
            )
        except OSError as exc:
            self._failed = True
            logger.info("sandbox_log_unavailable error_type=%s", type(exc).__name__)
            return
        orphan_guard.add(self._reader.pid)
        threading.Thread(target=self._read, args=(self._reader,), name="wright-sandbox-log", daemon=True).start()

    def _read(self, reader: subprocess.Popen) -> None:
        for line in reader.stdout or ():
            try:
                message = json.loads(line).get("eventMessage", "")
            except (ValueError, AttributeError):
                continue  # its first line says what it filters by
            self.take(message)
        reader.wait()
        orphan_guard.remove(reader.pid)

    def take(self, message: str) -> None:
        text, _, mark = message.rpartition("\n")
        refusal = _REFUSAL.match(text)
        if refusal is None:
            return  # also "2 duplicate reports for …", which came once in full before
        with self._lock:
            found = self._found.get(mark)
            if found is not None and len(found) < _REFUSALS_KEPT and refusal.groupdict() not in found:
                found.append(refusal.groupdict())

    def close(self) -> None:
        with self._lock:
            reader, self._reader, self._failed = self._reader, None, True
        if reader is not None and reader.poll() is None:
            reader.terminate()


sandbox_log = SandboxLog()


__all__ = ["SandboxLog", "sandbox_log"]
