"""The background console: serves the web page and runs the schedules of every project, with no window open."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

from ...application.composition.login_item import login_item
from ...application.session.sharing import release_name
from ...application.workspace.catalog import WorkspaceCatalog
from ...core.background_hosts import HostRecord, background_dir, live_hosts
from ...core.file_lock import FileLock, FileLockUnavailable
from ...core.logger import get_logger
from .process import own_command, spawn

logger = get_logger(__name__)

RESIDENT = "WRIGHT_BACKGROUND_CONSOLE"
_START_SECONDS = 45.0
_STOP_SECONDS = 30.0
# A console that fails this often in this time does not come back by itself.
_CRASHES, _CRASH_SECONDS = 5, 600.0


class ResidentError(RuntimeError):
    """The background console did not start."""


def supported() -> bool:
    return sys.platform != "win32"


def console() -> HostRecord | None:
    """The console that runs without a terminal, the one that stays first."""
    found = [host for host in live_hosts() if host.kind == "console" and host.url]
    return next((host for host in found if host.resident), found[0] if found else None)


def _switch() -> Path:
    return background_dir() / "off"


@contextlib.contextmanager
def _one_at_a_time() -> Iterator[None]:
    background_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
    with FileLock(background_dir() / "start.lock"):
        yield


def resident() -> HostRecord | None:
    return next((host for host in live_hosts() if host.resident and host.url), None)


def _launch(project_root: Path) -> subprocess.Popen:
    return spawn(["background", "run", "--workspace", str(project_root)], Path.home())


def start(project_root: Path | None = None) -> HostRecord:
    """The running background console, started if there is none. One of an older version is replaced when it is idle."""
    with _one_at_a_time():
        _switch().unlink(missing_ok=True)
        found = resident()
        if found is not None and (found.version == release_name() or found.working):
            return found
        if found is not None:
            _end(found)
        _wait_for_place()
        process = _launch(project_root or last_project() or Path.home())
        until = time.monotonic() + _START_SECONDS
        while time.monotonic() < until and process.poll() is None:
            if (host := resident()) is not None:
                return host
            time.sleep(0.1)
        if process.poll() is None:
            process.terminate()
        raise ResidentError("the background console did not start")


def _wait_for_place() -> None:
    """Until the process that looked after the last console is gone too: it lives a moment longer."""
    lock = FileLock(background_dir() / "resident.lock", blocking=False)
    until = time.monotonic() + _STOP_SECONDS
    while time.monotonic() < until:
        try:
            lock.acquire()
        except FileLockUnavailable:
            time.sleep(0.05)
            continue
        lock.release()
        return


def keep_schedules(project_root: Path) -> bool:
    """Have planned work go on after the last window. Whether a console was started for it: not where one runs, or was stopped for good."""
    if not supported() or _switch().exists() or resident() is not None:
        return False
    try:
        _launch(project_root)
    except OSError as exc:
        logger.warning("schedules do not run in the background: %s", exc)
        return False
    return True


def _end(host: HostRecord) -> bool:
    """Ask a process to end in order, and wait for it."""
    with contextlib.suppress(ProcessLookupError):
        os.kill(host.pid, signal.SIGTERM)
    until = time.monotonic() + _STOP_SECONDS
    while time.monotonic() < until:
        if all(other.pid != host.pid for other in live_hosts()):
            return True
        time.sleep(0.1)
    return False


def stop_all() -> tuple[int, list[HostRecord]]:
    """End everything in the background. Returns how many ended and those that did not."""
    with _one_at_a_time():
        _switch().touch()
        hosts = live_hosts()
        for host in hosts:
            with contextlib.suppress(ProcessLookupError):
                os.kill(host.pid, signal.SIGTERM)
        left = [host for host in hosts if not _end(host)]
        if not left:
            _wait_for_place()
        return len(hosts) - len(left), left


def stop_host(host: HostRecord) -> bool:
    return _end(host)


def stop_resident() -> None:
    """End the background console for good, and leave single sessions in the background alone."""
    with _one_at_a_time():
        _switch().touch()
        host = resident()
        if host is None:
            return
        if host.pid == os.getpid():
            os.kill(host.pid, signal.SIGTERM)  # it still answers whoever asked
            return
        if not _end(host):
            raise ResidentError("the background console is still running")
        _wait_for_place()


def starts_at_login() -> bool:
    return login_item().enabled


def starts_at_boot() -> bool:
    return login_item().starts_at_boot


def set_login_start(on: bool) -> Path:
    """Returns the file that says so to the system."""
    item = login_item()
    if on:
        home = os.environ.get("WRIGHT_HOME")
        item.enable([*own_command(), "background", "run"], environment={"WRIGHT_HOME": home} if home else {})
    else:
        item.disable()
    return item.path


def set_boot_start(on: bool) -> bool:
    """Start with the system, before anybody logs in, as on a server. False when the system did not allow it."""
    set_login_start(on)
    allowed = login_item().set_boot_start(on)
    if on and resident() is None:
        with _one_at_a_time():
            _switch().unlink(missing_ok=True)
        login_item().run_now()
    return allowed


def supervise(project_root: Path | None) -> int:
    """Run the console, and run it again after a crash. This is what the system starts at login."""
    background_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
    only = FileLock(background_dir() / "resident.lock", blocking=False)
    try:
        only.acquire()
    except FileLockUnavailable:
        return 0  # one is enough
    root = project_root or last_project() or Path.home()
    crashes: list[float] = []
    asked = False
    child: subprocess.Popen | None = None

    def end(*_: object) -> None:
        nonlocal asked
        asked = True
        if child is not None:
            child.terminate()

    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, end)
    while not asked:
        child = subprocess.Popen(
            [*own_command(), "--ui", "web", "--no-open", "--workspace", str(root)],
            env={**os.environ, RESIDENT: str(os.getpid())}, stdin=subprocess.DEVNULL,
        )
        if asked:
            child.terminate()
        code = child.wait()
        if asked or code in {0, -signal.SIGTERM, -signal.SIGINT}:
            return 0
        now = time.monotonic()
        crashes = [moment for moment in crashes if now - moment < _CRASH_SECONDS] + [now]
        logger.error("the background console ended with code %s", code)
        if len(crashes) >= _CRASHES:
            return 1
        time.sleep(min(30.0, 2.0 ** len(crashes)))
    return 0


def last_project() -> Path | None:
    """The project that was used last, if there is one yet."""
    projects = WorkspaceCatalog().list_projects()
    known = [item for item in projects["projects"] if item["exists"]]  # type: ignore[index,union-attr]
    chosen = next((item for item in known if item["selected"]), known[0] if known else None)
    return Path(str(chosen["root"])) if chosen else None


__all__ = [
    "RESIDENT", "ResidentError", "console", "keep_schedules", "last_project", "resident", "set_login_start", "start", "starts_at_login",
    "stop_all", "stop_host", "stop_resident", "supervise", "supported",
]
