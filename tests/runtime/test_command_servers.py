"""Commands that serve on a port: what the call reports about them."""

import socket
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from tests.runtime_helpers import free_port, tool_runtime_for_session
from wright.application.command import execution as command_execution
from wright.core.local_ports import port_serves
from wright.domain.model.session import Session


class Process:
    """Runs until it is stopped."""

    returncode = None

    def read_output(self, _limit):
        return b"" if self.returncode is None else None

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode

    def group_alive(self):
        return self.returncode is None

    def terminate(self, *, grace_seconds=2.0):
        self.returncode = -15
        return True

    def cwd_result(self):
        return None


@pytest.fixture
def listener():
    with socket.create_server(("127.0.0.1", 0)) as sock:
        yield sock


@pytest.fixture
def commands(tmp_path):
    session = Session.create("serve", tmp_path)
    runtime = tool_runtime_for_session(session)
    owner = runtime.capabilities.commands.execute.__self__
    yield owner
    owner.close()


def start(commands, ports, *, timeout=5, process=None, on_start=lambda: None, given=None):
    execution = SimpleNamespace(
        grant=SimpleNamespace(listen_ports=tuple(ports)), cwd=lambda: ".", display_path=str,
        start_shell=lambda _command, **options: (on_start(), (given if given is not None else []).append(options), process or Process())[2],
    )
    return commands.execute(
        command="serve", timeout=timeout, run_in_background=False, execution=execution, allow_background=True,
        emit_output=None, is_cancelled=lambda: False, root_turn_id="", run_id="", access_scope=None, set_cwd=None,
    )


def test_the_call_returns_once_the_server_answers(commands):
    port, opened = free_port(), []
    outcome = start(commands, [port], on_start=lambda: opened.append(socket.create_server(("127.0.0.1", port))))
    assert outcome.ok and outcome.data["serving"] == [f"http://localhost:{port}"] and "server_note" not in outcome.data
    assert commands.served_ports() == {port}
    assert commands.list(scope="session")["commands"][0]["ports"] == [port]
    commands.terminate(outcome.data["command_id"])
    assert commands.served_ports() == frozenset()
    opened[0].close()


def test_a_later_command_is_given_the_ports_served_when_it_starts(commands):
    port, opened, given = free_port(), [], []
    first = start(commands, [port], given=given, on_start=lambda: opened.append(socket.create_server(("127.0.0.1", port))))
    start(commands, [free_port()], timeout=0.3, given=given)
    assert given == [{}, {"reachable_ports": (port,)}]
    commands.terminate(first.data["command_id"])
    opened[0].close()


def test_a_taken_port_is_not_mistaken_for_the_new_server(commands, listener):
    port = listener.getsockname()[1]
    outcome = start(commands, [port])
    assert not outcome.ok and "another program" in outcome.error and commands.served_ports() == frozenset()


def test_a_server_already_started_is_named(commands):
    port, opened = free_port(), []
    start(commands, [port], on_start=lambda: opened.append(socket.create_server(("127.0.0.1", port))))
    assert "a command you already started" in start(commands, [port]).error
    opened[0].close()


def test_silence_and_exit_are_told_apart(commands):
    outcome = start(commands, [free_port()], timeout=0.3)
    assert outcome.data["serving"] == [] and "Nothing answers" in outcome.data["server_note"]
    ended = Process()
    ended.returncode = 1
    assert "The command ended" in start(commands, [free_port()], process=ended).data["server_note"]


def test_a_port_open_to_the_network_is_reported(commands, monkeypatch):
    monkeypatch.setattr(command_execution, "port_open_to_network", lambda _port: True)
    port, opened = free_port(), []
    outcome = start(commands, [port], on_start=lambda: opened.append(socket.create_server(("127.0.0.1", port))))
    assert outcome.data["open_to_network"] == [port] and "other devices" in outcome.data["server_note"]
    opened[0].close()


def test_a_relay_that_hangs_up_does_not_count_as_a_server():
    import threading

    with socket.create_server(("127.0.0.1", 0)) as relay:
        threading.Thread(target=lambda: relay.accept()[0].close(), daemon=True).start()
        assert not port_serves(relay.getsockname()[1])


def test_a_background_command_that_listens_without_saying_so_counts(commands):
    process, found = Process(), [frozenset(), frozenset({8123})]
    process.listening_ports = lambda: found[0] if len(found) == 1 else found.pop(0)
    execution = SimpleNamespace(grant=SimpleNamespace(listen_ports=()), cwd=lambda: ".", display_path=str,
                                start_shell=lambda _command, **_: process)
    outcome = commands.execute(
        command="serve", description="Start the\nsite", timeout=5, run_in_background=True, execution=execution, allow_background=True,
        emit_output=None, is_cancelled=lambda: False, root_turn_id="", run_id="", access_scope=None, set_cwd=None,
    )
    until = time.monotonic() + 5
    while not commands.served_ports():  # it takes a moment to listen
        assert time.monotonic() < until
        time.sleep(0.05)
    assert commands.served_ports() == {8123} and commands.in_background()[0]["ports"] == [8123]
    [listed] = commands.in_background()
    assert (listed["name"], listed["command"]) == ("Start the site", "serve")
    commands.terminate(outcome.data["command_id"])
    assert commands.served_ports() == frozenset()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows does not tell which ports a command listens on")
def test_the_ports_of_a_process_group_are_found():
    from wright.infrastructure.runtime.listeners import listening_ports

    script = "import socket, time\na = socket.create_server(('127.0.0.1', 0))\nprint(a.getsockname()[1], flush=True)\ntime.sleep(30)"
    server = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True, start_new_session=True)
    other = subprocess.Popen(["sleep", "30"], start_new_session=True)
    try:
        port = int(server.stdout.readline())
        assert listening_ports(server.pid) == {port}
        # Another command, as the test itself would count the server among its descendants.
        assert listening_ports(other.pid) == frozenset()
    finally:
        for process in (server, other):
            process.kill()
            process.wait()
        server.stdout.close()


def _launch(commands, script, notices):
    commands._notify = notices.append
    execution = SimpleNamespace(
        grant=SimpleNamespace(listen_ports=()), cwd=lambda: ".", display_path=str,
        start_shell=lambda _command, **_options: script,
    )
    return commands.execute(
        command="serve", timeout=5, run_in_background=True, execution=execution, allow_background=True,
        emit_output=None, is_cancelled=lambda: False, root_turn_id="", run_id="", access_scope=None, set_cwd=None,
    )


@pytest.mark.parametrize("returncode", [0, 1])
def test_a_background_command_that_ends_at_once_is_not_said_to_run(commands, returncode):
    notices, ended = [], Process()
    ended.returncode = returncode
    outcome = _launch(commands, ended, notices)
    assert outcome.ok is (returncode == 0)
    assert outcome.data["returncode"] == returncode and outcome.data["terminal"] is True
    assert "already ended" in outcome.data["message"] and "is running" not in outcome.data["message"]
    # The model just read it, so nothing wakes it for this later.
    assert notices == []


def test_the_end_of_a_background_command_is_announced_once_it_ran(commands):
    notices, process = [], Process()
    outcome = _launch(commands, process, notices)
    assert outcome.ok and "is running in the background" in outcome.data["message"] and notices == []
    process.returncode = 1
    deadline = time.monotonic() + 10
    while not notices and time.monotonic() < deadline:
        time.sleep(0.01)
    assert notices == [outcome.data["command_id"]]
