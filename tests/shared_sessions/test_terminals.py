"""Two people's terminals, that is two real processes, on one project and one session."""

from __future__ import annotations

import signal
import sys
import time

import pytest

from .conftest import tool

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="needs a POSIX terminal")

JOINED = "and this window has joined it"
MOVED = "The session continues here"


def ready(terminal) -> None:
    terminal.wait_for("Your instruction" if terminal.ui == "cli" else "Message Wright")


def allow_once(terminal, command: str) -> None:
    """Keys typed right after a request appears do not count as an answer, so take a moment."""
    terminal.wait_for(f"Command {command}")
    if terminal.ui == "cli":
        terminal.wait_for("Allow this?", after=f"Command {command}")
    time.sleep(1)
    if terminal.ui == "cli":
        terminal.send("y")
    else:
        terminal.type("\r")


def first_session(project, terminal, answer: str = "The first answer.") -> str:
    ready(terminal)
    project.script({"content": answer})
    terminal.send("the first question")
    terminal.wait_for(answer)
    [record] = (project.root / "home").glob("projects/*/live/*.json")
    return record.stem


def leave(terminal) -> None:
    if terminal.ui == "cli":
        terminal.send("/exit")
    else:
        terminal.type("\x03")
        terminal.type("\x03")
    assert terminal.process.wait(20) == 0, terminal.output


@pytest.mark.parametrize(("owner_ui", "guest_ui"), [("cli", "cli"), ("cli", "tui"), ("tui", "cli"), ("tui", "tui")])
def test_a_session_open_in_two_terminals(project, owner_ui, guest_ui):
    owner = project.terminal(owner_ui)
    session = first_session(project, owner)

    # The guest joins in the middle of a turn and sees all of it.
    project.script({"content": "An answer that is still being written.", "hold": "written"})
    owner.send("the second question")
    owner.wait_for("An answer that is still being")
    guest = project.terminal(guest_ui, "--resume", session)
    for text in ("the first question", "The first answer.", "the second question", "An answer that is still being", JOINED):
        guest.wait_for(text)
    project.release("written")
    guest.wait_until_gone("Queue a follow-up")

    # A message of the guest, and the approval it needs answered at the owner.
    project.script(tool("shell", command="echo run-by-guest"), {"content": "The guest was answered."})
    guest.send("asked by the guest")
    guest.wait_for("Command echo run-by-guest")
    allow_once(owner, "echo run-by-guest")
    for terminal in (owner, guest):
        terminal.wait_for("The guest was answered.")
    owner.wait_for("asked by the guest")  # not sooner: a permission request may cover it at once
    guest.wait_until_gone("Permission required") if guest_ui == "tui" else guest.wait_for("answered or withdrawn elsewhere")

    # The other way round.
    project.script(tool("shell", "call-2", command="echo run-by-owner"), {"content": "The owner was answered."})
    owner.send("asked by the owner")
    allow_once(guest, "echo run-by-owner")
    for terminal in (owner, guest):
        terminal.wait_for("The owner was answered.")
    guest.wait_for("asked by the owner")

    # Leaving ends nothing.
    leave(guest)
    project.script({"content": "The owner is still here."})
    owner.send("anybody there")
    owner.wait_for("The owner is still here.")
    assert project.owner(session)["pid"] == owner.process.pid


@pytest.mark.parametrize("ui", ["cli", "tui"])
def test_the_remaining_terminal_continues_after_a_kill(project, ui):
    owner = project.terminal("cli")
    session = first_session(project, owner)
    guest = project.terminal(ui, "--resume", session)
    guest.wait_for(JOINED)
    project.script({"content": "Half of an answer that never ends.", "hold": "never"})
    owner.send("a long question")
    guest.wait_for("Half of an answer that never")

    owner.kill()
    guest.wait_for(MOVED)
    guest.wait_for("What it had written so far is kept")
    assert project.wait_for_owner(session, guest.process.pid)["interface"] == ui

    project.script({"content": "The survivor answers."})
    guest.send("please go on")
    guest.wait_for("The survivor answers.")
    # The model is told what had been written, once.
    sent = str(project.model_requests()[-1]["messages"])
    assert sent.count("Half of an answer that never") == 1 and sent.count("a long question") == 1

    leave(guest)
    # Read from disk by a third process.
    again = project.terminal("cli", "--resume", session)
    for text in ("a long question", "Half of an answer that never", "The survivor answers."):
        again.wait_for(text)
    assert not again.shows("None")


@pytest.mark.parametrize("ui", ["cli", "tui"])
def test_the_remaining_terminal_continues_after_the_owner_leaves(project, ui):
    owner = project.terminal(ui)
    session = first_session(project, owner)
    guest = project.terminal(ui, "--resume", session)
    guest.wait_for(JOINED)
    leave(owner)
    guest.wait_for(MOVED)
    project.wait_for_owner(session, guest.process.pid)
    project.script({"content": "The guest carries on."})
    guest.send("next")
    guest.wait_for("The guest carries on.")
    assert not guest.shows("was cut off")


def test_a_queued_message_outlives_the_owner(project):
    owner = project.terminal("cli")
    session = first_session(project, owner)
    guest = project.terminal("cli", "--resume", session)
    guest.wait_for(JOINED)
    project.script({"content": "Busy with this for a while.", "hold": "never"}, {"content": "The waiting one is answered.", "when": "waits its turn"})
    owner.send("a long question")
    guest.wait_for("Busy with this for a")
    guest.send("this one waits its turn")
    owner.wait_for("this one waits its turn")
    owner.kill()
    guest.wait_for(MOVED)
    guest.wait_for("The waiting one is answered.")


def test_one_terminal_stops_the_turn_of_the_other(project):
    owner = project.terminal("cli")
    session = first_session(project, owner)
    guest = project.terminal("tui", "--resume", session)
    guest.wait_for(JOINED)
    project.script({"content": "word " * 200, "quirk": "slow"})
    owner.send("talk")
    guest.wait_for("word word word")
    guest.type("\x18")  # ctrl+x
    owner.wait_for("stopped from another window")
    guest.wait_for("Message Wright")
    # Modes are the session's, so they change in both.
    guest.send("/mode plan")
    owner.wait_for("Changed in another window: model fake-model, mode plan")


def test_two_terminals_with_a_session_each(project):
    """Same directory: both open, the second turn waits for the first and says so."""
    first, second = project.terminal("cli"), project.terminal("tui")
    ready(first)
    ready(second)
    project.script(
        {"content": "First is working.", "hold": "first-done", "when": "for the first"},
        {"content": "Second has its answer.", "when": "for the second"},
    )
    first.send("for the first")
    first.wait_for("First is working")
    second.send("for the second")
    second.wait_for("is working in this directory")
    assert not second.shows("Second has its answer.")
    project.release("first-done")
    second.wait_for("Second has its answer.")
    assert len(list((project.root / "home").glob("projects/*/live/*.json"))) == 2


def test_a_waiting_turn_can_be_cancelled_and_a_killed_process_frees_the_directory(project):
    first, second = project.terminal("cli"), project.terminal("cli")
    ready(first)
    ready(second)
    project.script(
        {"content": "First is working.", "hold": "never", "when": "for the first"},
        {"content": "Second has its answer.", "when": "once more"},
    )
    first.send("for the first")
    first.wait_for("First is working")
    second.send("for the second")
    second.wait_for("is working in this directory")
    second.type("\x03")
    second.wait_for("Your instruction")
    second.send("once more")
    first.process.send_signal(signal.SIGKILL)
    second.wait_for("Second has its answer.")
    assert not any("for the second" in str(item["messages"][-1]) for item in project.model_requests())


def test_ctrl_c_while_no_prompt_is_open_stops_the_work_and_not_the_session(project):
    """Between two prompts the terminal turns the key into a signal, as it does here."""
    terminal = project.terminal("cli")
    ready(terminal)
    project.script(
        {"content": "Busy with it.", "hold": "never", "when": "the long one"},
        {"content": "Still here.", "when": "and now"},
    )
    terminal.send("the long one")
    terminal.wait_for("Busy with it")
    terminal.process.send_signal(signal.SIGINT)
    terminal.wait_for("Your instruction", after="Busy with it")
    # With nothing left to stop it does nothing.
    terminal.process.send_signal(signal.SIGINT)
    terminal.send("and now")
    terminal.wait_for("Still here.")


def test_fork_session_leaves_the_running_one_alone(project):
    owner = project.terminal("cli")
    session = first_session(project, owner)
    copy = project.terminal("cli", "--resume", session, "--fork-session")
    copy.wait_for("The first answer.")
    assert not copy.shows(JOINED)
    project.script({"content": "Only in the copy."})
    copy.send("a question for the copy")
    copy.wait_for("Only in the copy.")
    assert not owner.shows("Only in the copy.")
    owners = {path.stem for path in (project.root / "home").glob("projects/*/live/*.json")}
    assert session in owners and len(owners) == 2
    assert "Only in the copy." not in project.checkpoint(session)


@pytest.mark.parametrize("ui", ["cli", "tui"])
def test_a_command_the_person_runs_is_seen_in_every_window_and_by_the_model(project, ui):
    owner = project.terminal(ui)
    session = first_session(project, owner)
    guest = project.terminal("tui", "--resume", session)
    guest.wait_for(JOINED)

    # Typed where the session does not run: it runs once, at the owner, and both see it.
    guest.send("!echo made-$((40 + 2)) >> made.txt; cat made.txt")
    for terminal in (owner, guest):
        terminal.wait_for("made-42")
    assert (project.workspace / "made.txt").read_text() == "made-42\n"
    before = len(project.model_requests())

    project.script({"content": "It says 42."})
    owner.send("what did it say")
    guest.wait_for("It says 42.")
    [request] = project.model_requests()[before:]
    texts = [str(message["content"]) for message in request["messages"] if message["role"] == "user"]
    assert "made-42" in texts[-2] and "ran this command themselves" in texts[-2]
    assert "what did it say" in texts[-1]

    # Opened again, the conversation still has it.
    leave(guest)
    again = project.terminal("tui", "--resume", session)
    again.wait_for("!echo made-")
    again.wait_for("It says 42.")
