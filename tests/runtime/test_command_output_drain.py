"""Output still on its way when a command exits belongs to its result."""

import time

import pytest

from wright.application.command.execution import CommandExecution
from wright.application.execution.identity import bind_identity
from wright.domain.model.session import Session


class Process:
    """A command that has exited; ``reads`` is what each later read finds, then nothing new."""

    returncode = 0

    def __init__(self, reads):
        self._reads = list(reads)

    def read_output(self, max_bytes):
        return self._reads.pop(0) if self._reads else b""

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode

    def group_alive(self):
        return False

    def terminate(self, *, grace_seconds=2.0):
        return True

    def cwd_result(self):
        return None


class Execution:
    grant = None

    def __init__(self, reads):
        self._reads = reads

    def start_shell(self, command):
        return Process(self._reads)

    def cwd(self):
        return "/work"

    def display_path(self, path):
        return "."


@pytest.fixture
def run(tmp_path):
    session = Session.create("drain", tmp_path)
    commands = CommandExecution(session, bind_identity(session))

    def execute(reads):
        return commands.execute(command="echo done", timeout=5, run_in_background=False, execution=Execution(reads),
                                allow_background=True, emit_output=None, is_cancelled=lambda: False,
                                root_turn_id="t", run_id="r", access_scope=None, set_cwd=None)

    yield execute
    commands.close()


def test_output_that_arrives_after_the_exit_is_kept(run):
    outcome = run([b"", b"", b"do", b"", b"ne\n", None])
    assert outcome.ok
    assert outcome.data["output"] == "done\n"


def test_a_pipe_nobody_closes_does_not_hold_the_result(run):
    # A child that left the process group can keep the pipe open for good.
    started = time.monotonic()
    outcome = run([b"done\n"])
    assert outcome.ok and outcome.data["output"] == "done\n"
    assert time.monotonic() - started < 3


def test_the_output_setting_limits_what_one_result_shows_not_what_is_kept(tmp_path):
    from wright.application.composition.settings import command_limits
    from wright.domain.model.settings import ToolsSettings

    session = Session.create("long", tmp_path)
    limits = command_limits(ToolsSettings(shell_output="10000"))
    commands = CommandExecution(session, bind_identity(session), limits=limits)
    lines = [f"line {number} passed\n".encode() for number in range(20_000)]
    lines[9_000] = b"FAILED tests/test_middle.py\n"
    outcome = commands.execute(command="pytest", timeout=60, run_in_background=False, execution=Execution([*lines, None]),
                               allow_background=True, emit_output=None, is_cancelled=lambda: False,
                               root_turn_id="t", run_id="r", access_scope=None, set_cwd=None)
    assert 9_000 < len(outcome.data["output"]) < 11_000
    assert outcome.data["storage_truncated"] is False
    commands.close()


def test_a_session_that_runs_no_command_leaves_no_folder(tmp_path):
    from wright.core.temp_files import temp_base

    before = set(temp_base().rglob("wright-cmd-*"))
    session = Session.create("goal", tmp_path)
    commands = CommandExecution(session, bind_identity(session))
    assert set(temp_base().rglob("wright-cmd-*")) == before
    commands.close()
