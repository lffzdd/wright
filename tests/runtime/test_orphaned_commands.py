"""A command must not outlive a Wright process that was killed."""

import os
import signal
import subprocess
import sys
import textwrap
import time

import pytest

from wright.infrastructure.runtime.orphan_guard import WATCH

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="a job object ends the commands on Windows")

WRIGHT = textwrap.dedent('''
    import sys, time
    from pathlib import Path
    from types import SimpleNamespace
    from wright.infrastructure.runtime.host import launch
    from wright.infrastructure.runtime.local import LocalExecutionBackend, LocalProcessHandle

    root = Path(sys.argv[1])
    backend = LocalExecutionBackend(root, lambda: root)
    for number, command in enumerate(sys.argv[2:]):
        scratch = root / f"scratch{number}"
        scratch.mkdir()
        grant = SimpleNamespace(execution_mode="host", cwd=SimpleNamespace(value=str(root)))
        handle = LocalProcessHandle(launch(command, grant, scratch, scratch / "cwd"), backend, scratch / "cwd")
        if command.endswith("# finishes"):
            handle.wait()
    (root / "ready").touch()
    time.sleep(60)
''')


def _until(condition, seconds=10):
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.02)
    return True


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _pid(path) -> int:
    assert _until(lambda: path.exists() and path.read_text().strip())
    return int(path.read_text())


@pytest.fixture
def killed_wright(tmp_path):
    def run(*commands):
        process = subprocess.Popen([sys.executable, "-c", WRIGHT, str(tmp_path), *commands])
        try:
            assert _until((tmp_path / "ready").exists)
        finally:
            process.send_signal(signal.SIGKILL)
            process.wait()
    return run


def test_a_running_command_and_its_children_end_with_a_killed_wright(tmp_path, killed_wright):
    killed_wright("echo $$ > shell; sleep 61 & echo $! > child; touch started; wait", "until test -f started; do sleep 0.1; done # finishes")
    pids = [_pid(tmp_path / "shell"), _pid(tmp_path / "child")]
    try:
        assert _until(lambda: not any(_alive(pid) for pid in pids)), pids
    finally:
        for pid in pids:
            if _alive(pid):
                os.kill(pid, signal.SIGKILL)


def test_a_command_that_ignores_the_polite_signal_is_still_ended(tmp_path, killed_wright):
    killed_wright("trap '' TERM; echo $$ > shell; touch started; while true; do sleep 0.2; done", "until test -f started; do sleep 0.1; done # finishes")
    pid = _pid(tmp_path / "shell")
    try:
        assert _until(lambda: not _alive(pid))
    finally:
        if _alive(pid):
            os.killpg(pid, signal.SIGKILL)


def test_what_a_finished_command_left_running_on_purpose_stays(tmp_path, killed_wright):
    """Same as after a normal exit: only commands still running are Wright's to end."""
    killed_wright("sleep 61 > /dev/null 2>&1 & echo $! > server # finishes")
    pid = _pid(tmp_path / "server")
    try:
        time.sleep(2)
        assert _alive(pid)
    finally:
        os.kill(pid, signal.SIGKILL)


@pytest.mark.parametrize("shell", ["/bin/sh", "/bin/dash", "/bin/bash"])
def test_the_watcher_works_in_every_shell_that_may_be_bin_sh(shell):
    """It is dash on Debian and Ubuntu, bash on Fedora and macOS."""
    if not os.path.exists(shell):
        pytest.skip(f"no {shell} here")
    running, finished = (
        subprocess.Popen(["/bin/sh", "-c", "trap '' TERM; echo ready; while :; do sleep 0.1; done"],
                         stdout=subprocess.PIPE, start_new_session=True)
        for _ in range(2)
    )
    try:
        for process in (running, finished):
            assert process.stdout.readline() == b"ready\n"
        watcher = subprocess.Popen([shell, "-c", WATCH], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        _, errors = watcher.communicate(f"+ {running.pid}\n+ {finished.pid}\n- {finished.pid}\n".encode(), timeout=10)
        assert errors == b""
        assert running.wait(5) == -signal.SIGKILL
        assert finished.poll() is None
    finally:
        for process in (running, finished):
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            process.stdout.close()
