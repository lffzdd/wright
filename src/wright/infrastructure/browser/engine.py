"""Runs the browser in a process of its own, behind an egress proxy of its own."""

from __future__ import annotations

import importlib.util
import json
import queue
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from ...core.local_ports import LOOPBACK
from ...domain.gateway.browser import BrowserError
from ...domain.gateway.runtime_protocols import EgressDecider
from ..runtime.egress_proxy import EgressLease, open_tcp_lease
from ..runtime.network import resolve_addresses
from ..runtime.sandbox_profile import clean_environment

INSTALL_HINT = (
    "Install it with: "
    'uv tool install --force "wright[browser] @ git+https://github.com/lffzdd/wright"'
)
NO_BROWSER_HINT = (
    "No Chrome or Edge was found on this computer. Tell the user to install Chrome, or a browser only for this with: "
    f'"{sys.executable}" -m playwright install chromium'
)
# A browser takes a few hundred megabytes; one nobody uses is closed.
IDLE_SECONDS = 15 * 60


# A website opens far more connections at once than a command does.
_CONNECTIONS = 256


def _resolve(host: str, port: int) -> list[str]:
    # No name service has a say in where the names of this computer lead.
    return list(LOOPBACK) if host == "localhost" or host.endswith(".localhost") else resolve_addresses(host, port)


def browser_available() -> bool:
    return importlib.util.find_spec("playwright") is not None


def why_unavailable() -> str:
    """What the model is told when no page can be opened here, empty when one can."""
    if sys.platform not in {"darwin", "linux"}:
        return "The browser is available on macOS and Linux only"
    if browser_available():
        return ""
    # Told only "install it with", the model ran that itself, over the Wright it was running in.
    return (
        "Browser support is not installed, so no page can be opened in this session. Do not install it yourself: that "
        "replaces the Wright you run in, and works only after a restart. Check what you can without a browser, such as "
        "the build, the tests or the server's answers. In your answer, say what you could not check and give the user "
        f"this. {INSTALL_HINT}"
    )


class Way(Protocol):
    def close(self) -> None: ...


class PlaywrightEngine:
    def __init__(
        self, decider: EgressDecider, *, idle_seconds: float = IDLE_SECONDS,
        open_lease: Callable[..., EgressLease] = open_tcp_lease,
    ):
        self._open_lease = open_lease
        self._decider = decider
        self._idle_seconds = idle_seconds
        self._lock = threading.Lock()
        self._process: subprocess.Popen[str] | None = None
        self._way: Way | None = None
        self._answers: queue.Queue[str | None] = queue.Queue()
        self._idle: threading.Timer | None = None

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def request(
        self, operation: str, arguments: dict[str, Any], *, timeout: float, cancelled: Callable[[], bool],
    ) -> dict[str, Any]:
        with self._lock:
            self._stop_idle_clock()
            if not self.running:
                self._stop()
                if operation != "open":
                    raise BrowserError("No page is open. Open one with browser_open first.")
                self._start()
            process, answers = self._process, self._answers
            assert process is not None and process.stdin is not None
            try:
                process.stdin.write(json.dumps({"operation": operation, "arguments": arguments}) + "\n")
                process.stdin.flush()
                line = self._wait(answers, timeout, cancelled)
            except OSError:
                line = None
            if line is None:
                self._stop()
                raise BrowserError("The browser stopped. Open the page again with browser_open.")
            self._start_idle_clock()
        answer = json.loads(line)
        if "error" in answer:
            error = answer["error"]
            raise BrowserError(NO_BROWSER_HINT if error == "NO_BROWSER" else error)
        return {**answer["ok"], "front": answer["front"], "news": answer["news"], "requested": answer["requested"]}

    def close(self) -> None:
        with self._lock:
            self._stop_idle_clock()
            self._stop()

    def _wait(self, answers: queue.Queue[str | None], timeout: float, cancelled: Callable[[], bool]) -> str | None:
        deadline = time.monotonic() + timeout
        while True:
            try:
                return answers.get(timeout=0.1)
            except queue.Empty:
                pass
            stopped = cancelled()
            if stopped or time.monotonic() >= deadline:
                # The answer would arrive at the next request, and a page in an
                # endless loop never gives one.
                self._stop()
                raise BrowserError(
                    "Cancelled; the browser was closed." if stopped else
                    f"The page did not answer within {timeout:.0f} seconds, so the browser was closed. "
                    "A script in it may never end. Open the page again with browser_open."
                )

    def _way_out(self) -> tuple[Way, str]:
        """What the browser's traffic goes through, and what the worker is told about it."""
        lease = self._open_lease(self._decider, resolver=_resolve, max_connections=_CONNECTIONS)
        return lease, str(lease.port)

    def _start(self) -> None:
        if reason := why_unavailable():
            raise BrowserError(reason)
        way, told = self._way_out()
        try:
            process = subprocess.Popen(
                [sys.executable, "-I", str(Path(__file__).with_name("worker.py"))],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                env={**clean_environment(), "WRIGHT_BROWSER_WAY": told}, start_new_session=True,
            )
        except BaseException:
            way.close()
            raise
        # Its own queue: an old process must not answer for this one.
        answers: queue.Queue[str | None] = queue.Queue()
        self._process, self._way, self._answers = process, way, answers

        def read() -> None:
            assert process.stdout is not None
            for line in process.stdout:
                answers.put(line)
            answers.put(None)

        threading.Thread(target=read, name="wright-browser", daemon=True).start()

    def _stop(self) -> None:
        process, way, self._process, self._way = self._process, self._way, None, None
        if way is not None:
            way.close()
        if process is None:
            return
        # Playwright's driver ends the browser once this process is gone.
        process.kill()
        process.wait()
        for stream in (process.stdin, process.stdout):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass

    def _start_idle_clock(self) -> None:
        clock = threading.Timer(self._idle_seconds, lambda: self._idled(clock))
        clock.daemon = True
        self._idle = clock
        clock.start()

    def _idled(self, clock: threading.Timer) -> None:
        with self._lock:
            # A request that came in at the same moment has replaced this clock.
            if self._idle is clock:
                self._stop()

    def _stop_idle_clock(self) -> None:
        if self._idle is not None:
            self._idle.cancel()
            self._idle = None


__all__ = ["INSTALL_HINT", "PlaywrightEngine", "browser_available", "why_unavailable"]
