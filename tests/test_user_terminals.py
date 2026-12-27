import queue
import threading
import time
from pathlib import Path

import pytest

from wright.application.command.user_terminals import (
    MAX_TERMINALS,
    TerminalError,
    UserTerminals,
)
from wright.domain.gateway.terminal import TerminalUnavailable


class FakeProcess:
    """Echoes input back as output; ends when ``finish`` is called or it is closed."""

    shell = "/bin/fakesh"

    def __init__(self):
        self.output: queue.Queue[bytes | None] = queue.Queue()
        self.sizes: list[tuple[int, int]] = []
        self.code: int | None = None
        self.closed = threading.Event()

    def read(self, timeout):
        try:
            return self.output.get(timeout=timeout)
        except queue.Empty:
            return b""

    def write(self, data):
        self.output.put(data)

    def resize(self, cols, rows):
        self.sizes.append((cols, rows))

    def exit_code(self):
        return self.code

    def finish(self, code):
        self.code = code
        self.output.put(None)

    def close(self):
        if not self.closed.is_set():
            self.closed.set()
            self.finish(-1)


class FakeLauncher:
    def __init__(self, reason=None):
        self.reason = reason
        self.spawned: list[tuple[Path, int, int, FakeProcess]] = []

    def unavailable_reason(self):
        return self.reason

    def spawn(self, cwd, cols, rows):
        if self.reason:
            raise TerminalUnavailable(self.reason)
        process = FakeProcess()
        self.spawned.append((cwd, cols, rows, process))
        return process


def _next(inbox, timeout=2.0):
    return inbox.get(timeout=timeout)


def _wait_for(predicate, timeout=10.0):
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "condition was not met in time"
        time.sleep(0.01)


def test_terminals_are_listed_per_project_and_clamp_their_size(tmp_path):
    launcher = FakeLauncher()
    terminals = UserTerminals(launcher)
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir(), two.mkdir()

    first = terminals.open(one, cols=10_000, rows=0)
    terminals.open(two)

    assert [row["terminal_id"] for row in terminals.list(one)] == [first["terminal_id"]]
    assert first["title"] == "fakesh 1" and first["shell"] == "fakesh" and first["running"] is True
    assert launcher.spawned[0][1:3] == (500, 1)
    terminals.shutdown()


def test_attach_replays_recent_output_then_streams_and_reports_the_exit(tmp_path):
    launcher = FakeLauncher()
    terminals = UserTerminals(launcher)
    terminal_id = terminals.open(tmp_path)["terminal_id"]
    process = launcher.spawned[0][3]

    terminals.write(terminal_id, "before\n")
    _wait_for(lambda: terminals.attach(terminal_id)[0] == "before\n")
    backlog, inbox = terminals.attach(terminal_id)
    assert backlog == "before\n"

    terminals.write(terminal_id, "héllo")
    assert _next(inbox) == ("output", "héllo")
    process.finish(3)
    assert _next(inbox) == ("exit", 3)
    assert terminals.list(tmp_path)[0]["running"] is False

    # A page that attaches after the end gets the output and the exit at once.
    late_backlog, late = terminals.attach(terminal_id)
    assert late_backlog == "before\nhéllo"
    assert _next(late) == ("exit", 3)
    terminals.shutdown()


def test_split_utf8_sequences_are_joined_before_they_reach_the_page(tmp_path):
    launcher = FakeLauncher()
    terminals = UserTerminals(launcher)
    terminal_id = terminals.open(tmp_path)["terminal_id"]
    _backlog, inbox = terminals.attach(terminal_id)
    encoded = "终端".encode()
    process = launcher.spawned[0][3]
    process.output.put(encoded[:2])
    process.output.put(encoded[2:])

    received = ""
    while received != "终端":
        kind, text = _next(inbox)
        assert kind == "output"
        received += text
    terminals.shutdown()


def test_rename_close_and_the_open_limit(tmp_path):
    terminals = UserTerminals(FakeLauncher())
    terminal_id = terminals.open(tmp_path)["terminal_id"]

    assert terminals.rename(terminal_id, "  build   watch ")["title"] == "build watch"
    with pytest.raises(TerminalError):
        terminals.rename(terminal_id, "   ")

    for _ in range(MAX_TERMINALS - 1):
        terminals.open(tmp_path)
    with pytest.raises(TerminalError, match="at most"):
        terminals.open(tmp_path)

    terminals.close(terminal_id)
    assert terminal_id not in {row["terminal_id"] for row in terminals.list(tmp_path)}
    with pytest.raises(TerminalError):
        terminals.write(terminal_id, "x")
    terminals.shutdown()
    assert terminals.list(tmp_path) == []


def test_an_unavailable_launcher_is_reported_and_refuses_to_open(tmp_path):
    terminals = UserTerminals(FakeLauncher("no pty here"))

    assert terminals.unavailable_reason() == "no pty here"
    with pytest.raises(TerminalError, match="no pty here"):
        terminals.open(tmp_path)


def test_command_marks_report_when_a_command_is_running(tmp_path):
    launcher = FakeLauncher()
    terminals = UserTerminals(launcher)
    terminal_id = terminals.open(tmp_path)["terminal_id"]
    process = launcher.spawned[0][3]
    _backlog, inbox = terminals.attach(terminal_id)
    assert terminals.list(tmp_path)[0]["busy"] is False

    # A mark split across two reads still counts.
    process.output.put(b"$ sleep 5\r\n\x1b]13")
    process.output.put(b"3;C\x07")
    events = [_next(inbox), _next(inbox), _next(inbox)]
    assert events[-1] == ("busy", True)
    assert terminals.list(tmp_path)[0]["busy"] is True

    process.output.put(b"\x1b]133;D\x07$ ")
    assert _next(inbox) == ("output", "\x1b]133;D\x07$ ")
    assert _next(inbox) == ("busy", False)

    # Only changes are sent; a repeated mark is quiet.
    process.output.put(b"\x1b]133;A\x07")
    assert _next(inbox) == ("output", "\x1b]133;A\x07")
    process.output.put(b"\x1b]133;C\x07")
    assert _next(inbox) == ("output", "\x1b]133;C\x07")
    assert _next(inbox) == ("busy", True)
    process.finish(0)
    assert _next(inbox) == ("exit", 0)
    assert terminals.list(tmp_path)[0]["busy"] is False
    terminals.shutdown()
