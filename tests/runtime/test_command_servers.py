"""Commands that serve on a port: what the call reports about them."""

import socket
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
