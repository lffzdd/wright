"""What the system says the sandbox refused, and what a failed command's result makes of it."""

import json
from pathlib import Path

import pytest

from tests.runtime.test_network_denial_result import Execution, Process
from wright.application.command.execution import CommandExecution
from wright.application.command.sandbox_denial import (
    already_there_message,
    describe_sandbox_denial,
    refusal_message,
    refused_file,
    withheld_message,
)
from wright.application.execution.identity import bind_identity
from wright.domain.gateway.runtime_types import ExecutionPath
from wright.domain.model.session import Session
from wright.domain.policy.permission.types import InvocationGrant, InvocationIdentity
from wright.infrastructure.runtime import sandbox_log as module
from wright.infrastructure.runtime.sandbox_log import SandboxLog

WRITE = {"program": "touch", "operation": "file-write-create", "target": "/Users/me/other/x"}
LOOKUP = {"program": "node", "operation": "network-outbound", "target": "/private/var/run/mDNSResponder"}


@pytest.fixture
def log(monkeypatch):
    log = SandboxLog()
    monkeypatch.setattr(log, "_start", lambda: None)
    return log


def test_each_command_finds_its_own_refusals_once(log):
    first, second = log.mark(), log.mark()
    for _ in range(2):
        log.take(f"Sandbox: touch(41) deny(1) file-write-create /Users/me/other/x\n{first}")
    log.take(f"2 duplicate reports for Sandbox: touch(41) deny(1) file-write-create /Users/me/other/x\n{first}")
    log.take(f"Sandbox: My App(7) deny(1) file-read-data /Users/me/a b.txt\n{second}")
    log.take("Sandbox: x(1) deny(1) file-read-data /a\nsomeone-else")
    assert log.refusals(first) == [WRITE]
    assert log.refusals(second) == [{"program": "My App", "operation": "file-read-data", "target": "/Users/me/a b.txt"}]


def test_a_reader_that_may_not_read_the_log_is_not_started_again(monkeypatch):
    started = []

    class Ended:
        pid, stdout = 0, ()

        def __init__(self, *args, **kwargs):
            started.append(args)

        def poll(self):
            return 64

        def wait(self):
            return 64

    monkeypatch.setattr(module, "orphan_guard", type("Guard", (), {"add": lambda *_: None, "remove": lambda *_: None})())
    monkeypatch.setattr(module.subprocess, "Popen", Ended)
    log = SandboxLog()
    marks = [log.mark() for _ in range(4)]
    assert len(started) == 1 and log.refusals(marks[-1]) == []


def test_files_that_programs_write_in_passing_do_not_count():
    passing = [{**WRITE, "target": target} for target in (
        "/dev/tty", "/lib/__pycache__/a.pyc", "/Users/me/Library/Caches/com.apple.DeveloperTools")]
    assert refused_file(passing) == "" and refusal_message(passing, "") == ""
    assert refused_file([*passing, WRITE]) == WRITE["target"]


def test_a_silent_refusal_is_told_without_blaming_it():
    told = refusal_message([WRITE], "1 test failed")
    assert "touch write /Users/me/other/x" in told and "another reason" in told
    assert "another reason" not in refusal_message([WRITE], "touch: x: Operation not permitted")


def test_a_direct_connection_is_told_only_when_the_output_is_about_one():
    assert "HTTP_PROXY" in refusal_message([LOOKUP], "Error: getaddrinfo ENOTFOUND db.example.com")
    assert refusal_message([LOOKUP], "expected 1 to equal 2") == ""


def test_a_kept_back_variable_is_named_only_when_the_output_is_about_it():
    assert "outside_sandbox" in withheld_message("KeyError: 'TEST_API_KEY'", ["TEST_API_KEY", "OTHER_TOKEN"])
    assert withheld_message("MY_TEST_API_KEY_2 is missing", ["TEST_API_KEY"]) == ""


@pytest.mark.parametrize(("command", "cwd", "told"), [
    ("cd web && npm run build", "web", True), ("cd ./web/; ls", "web", True), ("cd packages/web && ls", "packages/web", True),
    ("cd web && ls", ".", False), ("cd nosuch && ls", "web", False), ("cd ../web && ls", "web", False), ("ls web", "web", False),
])
def test_entering_the_current_folder_again_is_explained(command, cwd, told):
    output = "/bin/bash: line 1: cd: web: No such file or directory"
    assert bool(already_there_message(command, output, cwd)) is told


def test_the_system_fills_in_a_path_the_output_leaves_out(tmp_path):
    def path(value):
        return ExecutionPath("local", str(value))
    grant = InvocationGrant(InvocationIdentity("s"), "local", path(tmp_path), frozenset({"shell"}),
                            shell_readable=(path(tmp_path),), shell_writable=(path(tmp_path),))
    assert describe_sandbox_denial("Operation not permitted", grant)["path"] == ""
    assert describe_sandbox_denial("Operation not permitted", grant, "/Users/me/other/x")["path"] == "/Users/me/other/x"


def test_a_failed_command_tells_what_was_refused(tmp_path: Path):
    class Quiet(Process):
        def __init__(self):
            self._chunks = [b"could not save\n", None]

        def network_denials(self):
            return []

        def sandbox_refusals(self):
            return [WRITE]

    class Runs(Execution):
        def start_shell(self, command):
            return Quiet()

    session = Session.create("refusals", tmp_path)
    outcome = CommandExecution(session, bind_identity(session)).execute(
        command="save", description="", timeout=5, run_in_background=False, execution=Runs(), allow_background=True,
        emit_output=None, is_cancelled=lambda: False, root_turn_id="t", run_id="r", access_scope=None, set_cwd=None,
    )
    assert not outcome.ok and "/Users/me/other/x" in outcome.data["message"] and "sandbox_denial" not in outcome.data
    json.dumps(outcome.data)
