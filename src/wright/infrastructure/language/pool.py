"""The language servers of this process, started at the first edit that needs one."""

from __future__ import annotations

import atexit
import shlex
import shutil
import sys
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from ...core.logger import get_logger
from ...core.temp_files import private_directory
from ...domain.gateway.runtime_types import CodeProblem, ExecutionPath
from ...domain.policy.permission.types import InvocationGrant, InvocationIdentity
from ..runtime.command_cache import add_installed, link_into_home, project_cache
from ..runtime.sandbox import launch
from ..runtime.sandbox_profile import SandboxUnavailable
from .catalog import LanguageServer, installed_command, project_of, server_for
from .connection import ServerGone
from .server import RunningServer

logger = get_logger(__name__)

# The first edit also pays for the start of the server and a look at the code before it.
_FIRST_LIMIT = 12.0
_LIMIT = 6.0
_IDLE_SECONDS = 15 * 60
_MAX_RUNNING = 4
_MAX_CHARS = 1_000_000
# A server that does not start or has crashed is left alone for a while.
_RETRY_SECONDS = 10 * 60

_Key = tuple[str, Path]


class LanguageServers:
    def __init__(self, start: Callable[[list[str], Path, Path], tuple[Any, Path]] | None = None) -> None:
        self._start = start or _start_in_sandbox
        self._running: dict[_Key, RunningServer] = {}
        self._failed: dict[_Key, float] = {}
        self._lock = threading.Lock()
        self._sweeper: threading.Timer | None = None

    def check_edit(
        self, path: Path, before: str | None, after: str, *, workspace: Path, hidden: Iterable[Path] = (),
        cancelled: Callable[[], bool] = lambda: False,
    ) -> list[tuple[Path, CodeProblem]]:
        """What an edit broke. Never raises and never takes long: an edit does not depend on it."""
        server = server_for(path)
        if server is None or not path.is_relative_to(workspace) or max(len(before or ""), len(after)) > _MAX_CHARS:
            return []
        project = project_of(server, path, workspace)
        if project is None:
            return []
        key = (server.name, project)
        try:
            running, limit = self._server(key, server, workspace)
            if running is None:
                return []
            if not running.lock.acquire(timeout=limit):
                return []
            try:
                found = running.check_edit(path, before, after, limit=limit, cancelled=cancelled)
            finally:
                running.lock.release()
        except TimeoutError:
            return []
        except (ServerGone, SandboxUnavailable, OSError, ValueError, RuntimeError) as exc:
            logger.warning("language server %s is not used for now: %s", server.name, exc)
            self._give_up(key)
            return []
        if not running.alive:
            self._give_up(key)
        hidden = tuple(hidden)
        return [item for item in found if not any(item[0].is_relative_to(place) for place in hidden)]

    def _server(self, key: _Key, server: LanguageServer, workspace: Path) -> tuple[RunningServer | None, float]:
        with self._lock:
            running = self._running.get(key)
            if running is not None and running.alive:
                return running, _LIMIT
            if time.monotonic() < self._failed.get(key, 0):
                return None, 0
            command = installed_command(server, key[1], workspace)
            if command is None:
                return None, 0
            process, scratch = self._start(command, key[1], workspace)
            running = self._running[key] = RunningServer(server, key[1], process, scratch)
            surplus = sorted(self._running, key=lambda item: self._running[item].used_at)[:-_MAX_RUNNING]
            stopped = [self._running.pop(item) for item in surplus]
            self._sweep_later()
        _stop_in_background(stopped)
        return running, _FIRST_LIMIT

    def _give_up(self, key: _Key) -> None:
        with self._lock:
            self._failed[key] = time.monotonic() + _RETRY_SECONDS
            running = self._running.pop(key, None)
        _stop_in_background([running] if running is not None else [])

    def _sweep_later(self) -> None:
        if self._sweeper is None and self._running:
            self._sweeper = threading.Timer(60, self._sweep)
            self._sweeper.daemon = True
            self._sweeper.start()

    def _sweep(self) -> None:
        """Servers take hundreds of megabytes; one that nobody needs any more ends."""
        with self._lock:
            self._sweeper = None
            old = time.monotonic() - _IDLE_SECONDS
            idle = [key for key, running in self._running.items() if running.used_at < old and not running.lock.locked()]
            stopped = [self._running.pop(key) for key in idle]
            self._sweep_later()
        for running in stopped:
            running.stop()

    def close(self) -> None:
        with self._lock:
            stopped, self._running = list(self._running.values()), {}
            if self._sweeper is not None:
                self._sweeper.cancel()
                self._sweeper = None
        for running in stopped:
            running.stop(grace=0.2)


def _stop_in_background(servers: list[RunningServer]) -> None:
    for running in servers:
        threading.Thread(target=running.stop, name="wright-language-stop", daemon=True).start()


def _start_in_sandbox(command: list[str], project: Path, workspace: Path) -> tuple[Any, Path]:
    """Start the server like a command of the agent, but offline and unable to change the project.

    A server runs code of the project, such as TypeScript plugins and Rust build
    scripts, which nobody has looked at.
    """
    if sys.platform == "win32":
        raise SandboxUnavailable("language servers do not run on Windows yet")
    scratch = private_directory("wright-language-")
    try:
        cache = project_cache(workspace)
        if cache is not None:
            link_into_home(scratch, cache)
            add_installed(cache, rust=(project / "Cargo.toml").is_file())
        cwd = ExecutionPath("local", str(project))
        grant = InvocationGrant(
            InvocationIdentity("language-server"), "local", cwd, frozenset({"shell"}),
            shell_readable=(ExecutionPath("local", str(workspace)),), shell_writable=(ExecutionPath("local", str(scratch)),),
        )
        line = f"exec {shlex.join(command)} 2>{shlex.quote(str(scratch / 'stderr.log'))}"
        process, _lease = launch(line, grant, scratch, scratch / "cwd", cache=cache, interactive=True)
    except BaseException:
        shutil.rmtree(scratch, ignore_errors=True)
        raise
    return process, scratch


language_servers = LanguageServers()
atexit.register(language_servers.close)
