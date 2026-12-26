"""What a command writes after it went to the background still belongs to the session's changes."""

import time
from dataclasses import replace

import pytest

from tests.runtime_helpers import tool_runtime_for_session
from wright.application.workspace.journal import SessionChangeJournal
from wright.domain.model.session import Session
from wright.infrastructure.tools.command.command import execute_command

LATE = "sleep 1; echo hi > late.txt"


@pytest.fixture
def runtime(tmp_path, monkeypatch, git_workspace_other):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    session = Session.create("work", git_workspace_other)
    session.begin_user_turn("work")
    return tool_runtime_for_session(session, workspace_dir=git_workspace_other, file_journal=SessionChangeJournal(session))


def changed(runtime):
    return [row["path"] for row in runtime.file_journal.projection()["changes"]]


@pytest.mark.parametrize("options", [{"timeout": 0.2}, {"run_in_background": True}])
def test_a_file_written_later_is_recorded_before_anyone_hears_of_the_end(runtime, options):
    result = execute_command(LATE, runtime=runtime, **options)
    commands = runtime.capabilities.commands
    assert changed(runtime) == []
    assert commands.wait(result.data["command_id"], timeout=20)["terminal"]
    assert changed(runtime) == ["late.txt"]


def test_a_command_that_ended_before_it_was_watched_is_recorded_too(runtime, monkeypatch):
    hold = runtime.file_journal.hold

    def slow_hold(command_id, *args, **kwargs):
        hold(command_id, *args, **kwargs)
        assert runtime.capabilities.commands.wait(command_id, timeout=20)["terminal"]

    monkeypatch.setattr(runtime.file_journal, "hold", slow_hold)
    execute_command(LATE, runtime=runtime, run_in_background=True)
    assert changed(runtime) == ["late.txt"]


def test_what_a_stopped_command_had_written_is_recorded(runtime):
    result = execute_command("echo hi > late.txt; sleep 30", runtime=runtime, run_in_background=True)
    path = runtime.file_journal.execution_root / "late.txt"
    deadline = time.monotonic() + 10
    while not path.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert runtime.capabilities.commands.terminate(result.data["command_id"])["terminated"]
    assert changed(runtime) == ["late.txt"]


def test_a_failing_record_does_not_keep_the_command_from_ending(runtime, monkeypatch):
    def broken(command_id):
        raise OSError("disk full")

    monkeypatch.setattr(runtime.file_journal, "finish_held", broken)
    result = execute_command(LATE, runtime=runtime, timeout=0.2)
    assert runtime.capabilities.commands.wait(result.data["command_id"], timeout=20)["terminal"]


def test_a_file_a_command_leaves_behind_is_named_in_its_result(runtime):
    result = execute_command("echo x > uv.lock", runtime=runtime)
    assert result.to_model_dict()["data"]["created_files"] == ["uv.lock"]


def test_a_command_cancelled_in_the_foreground_leaves_its_output_and_its_changes(runtime):
    path = runtime.file_journal.execution_root / "late.txt"
    stopped = replace(runtime, cancellation_check=path.exists)
    result = execute_command("echo 'step 1'; echo hi > late.txt; sleep 30", runtime=stopped)
    assert not result.ok and "cancelled" in result.err
    assert "step 1" in result.to_model_dict()["data"]["output"]
    assert changed(runtime) == ["late.txt"]
