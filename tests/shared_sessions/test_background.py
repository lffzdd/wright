"""Work that goes on after its terminal, with real processes and real terminals."""

from __future__ import annotations

import signal
import sys
import time

import pytest

from .conftest import tool
from .test_terminals import JOINED, allow_once, first_session, leave, ready

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Wright ends with its console on Windows")

UIS = ["cli", "tui"]


@pytest.mark.parametrize("ui", UIS)
def test_a_closed_window_does_not_end_the_turn(project, ui):
    first = project.terminal(ui)
    session = first_session(project, first)
    project.script({"content": "Half of the long answer.", "hold": "go"}, {"content": "And then it asked again."})
    first.send("a long question")
    first.wait_for("Half of the long answer")
    pid = first.pid
    first.close_window()

    project.wait_until(lambda: [item["state"] for item in project.running()] == ["working"], "it is not listed as working")
    assert project.running()[0]["background"] and project.owner(session)["pid"] == pid
    second = project.terminal("tui", "--resume", session)
    for text in ("a long question", "Half of the long answer", JOINED):
        second.wait_for(text)
    project.release("go")
    # Done, the process ends, and the window that looks at the session has it from then on.
    project.wait_for_owner(session, second.pid)
    assert second.shows("Half of the long answer.")
    assert project.background_pids() == []
    second.send("anything else")
    second.wait_for("And then it asked again.")


@pytest.mark.parametrize("ui", UIS)
def test_a_question_waits_for_whoever_comes_back(project, ui):
    first = project.terminal(ui)
    session = first_session(project, first)
    project.script(tool("shell", command="echo asked-in-the-dark"), {"content": "It was allowed."})
    first.send("run it")
    first.wait_for("Command echo asked-in-the-dark")
    first.close_window()
    time.sleep(4)  # longer than a finished process stays
    assert [item["state"] for item in project.running()] == ["waiting"]
    second = project.terminal("tui", "--resume", session)
    allow_once(second, "echo asked-in-the-dark")
    second.wait_for("It was allowed.")


@pytest.mark.parametrize("ui", UIS)
def test_a_window_closed_without_work_leaves_nothing_behind(project, ui):
    terminal = project.terminal(ui)
    first_session(project, terminal)
    terminal.close_window()
    project.wait_until(lambda: not project.running() and not project.background_pids(), "a process stayed")


@pytest.mark.parametrize("ui", UIS)
def test_leaving_with_work_going_on_asks_what_to_do(project, ui):
    first = project.terminal(ui)
    session = first_session(project, first)
    project.script({"content": "Working on it.", "hold": "go"})
    first.send("a long question")
    first.wait_for("Working on it.")
    first.send("/exit")
    first.wait_for("What should happen to it?")
    first.wait_for("Go on in the background")
    time.sleep(0.5)
    if ui == "cli":
        first.send("1")
    else:
        first.type("1")
    assert first.process.wait(20) == 0  # the shell has its prompt again
    first.wait_for(f"wright background attach {session}")
    assert [item["state"] for item in project.running()] == ["working"]
    code, output = project.command("background", "stop", session[:8])
    assert code == 0 and "Its conversation is saved" in output
    assert project.running() == [] and project.background_pids() == []
    again = project.terminal("cli", "--resume", session)
    again.wait_for("a long question")


@pytest.mark.parametrize("ui", UIS)
def test_the_command_to_leave(project, ui):
    terminal = project.terminal(ui)
    project.wait_until_idle(first_session(project, terminal))
    terminal.send("/background")
    terminal.wait_for("Nothing is going on")
    project.script({"content": "Working on it.", "hold": "go"})
    terminal.send("a long question")
    terminal.wait_for("Working on it.")
    terminal.send("/background")
    assert terminal.process.wait(20) == 0
    project.release("go")
    project.wait_until(lambda: not project.background_pids(), "it did not end after its work")
    assert "Working on it." in project.checkpoint(next(project.saved.glob("*.json")).stem)


def test_turned_off_the_work_ends_with_the_window(project):
    project.command("--version")
    project.env["WRIGHT_SESSION_KEEP_RUNNING"] = "false"
    terminal = project.terminal("cli")
    first_session(project, terminal)
    project.script({"content": "Working on it.", "hold": "never"})
    terminal.send("a long question")
    terminal.wait_for("Working on it.")
    terminal.close_window()
    project.wait_until(lambda: not project.running(), "it went on")


def test_a_stopped_and_continued_job_goes_on(project):
    terminal = project.terminal("cli")
    ready(terminal)
    terminal.signal(signal.SIGSTOP)
    project.wait_until(lambda: _state(terminal.process.pid).startswith("T"), "the shell's process did not stop with it")
    terminal.process.send_signal(signal.SIGCONT)
    terminal.signal(signal.SIGCONT)
    project.script({"content": "Awake again."})
    terminal.send("hello")
    terminal.wait_for("Awake again.")
    leave(terminal)


def _state(pid: int) -> str:
    import subprocess

    return subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()


def test_whoever_kills_the_started_process_ends_wright(project):
    terminal = project.terminal("cli")
    first_session(project, terminal)
    assert terminal.pid
    terminal.process.kill()
    project.wait_until(lambda: not project.running(), "it stayed")


def test_a_task_started_in_the_background(project):
    project.script(tool("shell", command="echo from-the-dark"), {"content": "Done without a window."})
    code, output = project.command("--bg", "do this", "--execution-mode", "host")
    assert code == 0 and "goes on in the background" in output, output
    session = output.split()[1]
    project.wait_until(lambda: [item["state"] for item in project.running()] == ["waiting"], "it did not ask")
    terminal = project.terminal("tui", "--resume", session)
    allow_once(terminal, "echo from-the-dark")
    terminal.wait_for("Done without a window.")


def test_a_task_that_cannot_start_says_why(project):
    code, output = project.command("--bg", "do this", "--attach", "missing.txt")
    assert code == 1 and "missing.txt" in output
    code, output = project.command("--bg")
    assert code == 2 and "--bg needs a task" in output
