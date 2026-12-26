"""The web console, an editor and ``wright -p`` on sessions that another real process runs."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from ..acp.client import Client, allow
from .conftest import TIMEOUT, tool

REQUEST = "session/request_permission"


def wait_for(condition, what: str) -> None:
    deadline = time.monotonic() + TIMEOUT
    while not condition():
        assert time.monotonic() < deadline, what
        time.sleep(0.05)


def started(project, answer: str = "The first answer."):
    """An editor with a session that has had one turn."""
    editor = project.editor()
    session = editor.new_session()
    project.script({"content": answer})
    assert editor.prompt(session, "the first question")["result"]["stopReason"] == "end_turn"
    return editor, session


def last_text(snapshot: dict) -> str:
    return str(snapshot["history"][-1])


# The web console


def test_the_web_console_joins_a_session_of_an_editor(project):
    editor, session = started(project)
    editor.reply = lambda request: None  # the person looks at the web page
    web = project.web()
    snapshot = web.post("/sessions", resume=session)
    assert "The first answer." in str(snapshot["history"])
    [listed] = [item for item in web.get("/sessions") if item["session_id"] == session]
    assert listed["running_in"]["pid"] == editor.process.pid

    page = web.page(session)
    project.script(tool("shell", command="echo from-the-page"), {"content": "Answered for the page."})
    page.ask("asked on the page")
    editor.until(lambda m: m.get("method") == REQUEST, "request in the editor")
    asked = page.wait_for("interaction.requested")
    page.answer(asked["payload"]["request_id"], "allow_once")
    page.wait_for("turn.completed")
    assert "from-the-page" in json.dumps(page.wait_for("tool.finished"))
    wait_for(lambda: "Answered for the page." in editor.text(), "the editor never showed the answer")
    assert any("asked on the page" in str(update) for update in editor.updates("user_message_chunk"))

    # The other way round: asked and answered in the editor, and the page's card goes away.
    editor.reply = lambda request: allow()
    project.script(tool("shell", "call-2", command="echo from-the-editor"), {"content": "Answered for the editor."})
    assert editor.prompt(session, "asked in the editor")["result"]["stopReason"] == "end_turn"
    page.wait_for("command.accepted", lambda frame: frame["payload"].get("prompt") == "asked in the editor")
    request_ids = {item["payload"]["request_id"] for item in page.frames if item["type"] == "interaction.requested"}
    for request_id in request_ids:
        page.wait_for("interaction.resolved", lambda frame, wanted=request_id: frame["payload"]["request_id"] == wanted)

    # Model and permissions belong to the session, not to a window.
    web.post(f"/sessions/{session}/model", model="fake/other-model")
    wait_for(lambda: "other-model" in str(editor.updates("config_option_update")), "the editor kept the old model")

    # Panels and pages that read through the owner.
    assert web.snapshot(session)["session"]["model"].endswith("other-model")
    assert web.get(f"/sessions/{session}/snapshot?transcript=false").get("history") is None
    web.post(f"/sessions/{session}/close")
    project.script({"content": "Still here."})
    assert editor.prompt(session, "after the page left")["result"]["stopReason"] == "end_turn"


@pytest.mark.parametrize("how", ["exit", "kill"])
def test_an_open_page_continues_the_session_when_its_owner_ends(project, how):
    editor, session = started(project)
    web = project.web()
    web.post("/sessions", resume=session)
    page = web.page(session)
    project.script({"content": "Half an answer.", "hold": "never"})
    editor.begin(session, "a long question")
    wait_for(lambda: "Half an answer" in page.text(), "the page never showed the running turn")

    editor.process.kill() if how == "kill" else editor.disconnect()
    # As events, or in the view the page loads once the session has moved.
    for code in ("error.session_owner_stopped", "notice.session_continues_here"):
        wait_for(lambda code=code: code in json.dumps(page.frames), f"the page was not told {code}")
    assert not any(frame["type"] == "turn.cancelled" for frame in page.frames)
    project.wait_for_owner(session, web.process.pid)
    snapshot = web.snapshot(session)
    assert str(snapshot["history"]).count("Half an answer.") == 1
    assert "None" not in last_text(snapshot)

    project.script({"content": "The page goes on."})
    page.ask("go on")
    page.wait_for("turn.completed")
    assert "The page goes on." in last_text(web.snapshot(session))


@pytest.mark.parametrize("seconds", [1, 7])
def test_a_console_nobody_watches_does_not_take_a_session_over(project, seconds):
    """Opened again soon, or after the console has let go of it."""
    editor, session = started(project)
    web = project.web()
    web.post("/sessions", resume=session)
    editor.disconnect()
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        assert not list((project.root / "home").glob("projects/*/live/*.json")), "the console took it"
        time.sleep(0.02)
    # Opening it is all it takes to have it again.
    assert "The first answer." in str(web.post("/sessions", resume=session)["history"])
    assert project.owner(session)["pid"] == web.process.pid


# Editors


def test_an_editor_joins_a_session_of_the_web_console(project):
    web = project.web()
    project.script({"content": "Written for the page."})
    session = web.post("/sessions", prompt="asked on the page")["session"]["session_id"]
    page = web.page(session)
    wait_for(lambda: "Written for the page." in str(web.snapshot(session)["history"]), "no answer")

    editor = project.editor()
    editor.call("session/load", sessionId=session, cwd=str(project.workspace), mcpServers=[])
    wait_for(lambda: "Written for the page." in editor.text(), "the editor got no history")
    editor.reply = lambda request: None
    project.script(tool("shell", command="echo from-the-editor"), {"content": "Answered for the editor."})
    running = editor.begin(session, "asked in the editor")
    asked = page.wait_for("interaction.requested")
    editor.until(lambda m: m.get("method") == REQUEST)
    page.answer(asked["payload"]["request_id"], "allow_once")
    assert editor.response(running)["result"]["stopReason"] == "end_turn"
    assert "Answered for the editor." in editor.text()

    # Closing the editor leaves the session where it is.
    editor.disconnect()
    assert project.owner(session)["pid"] == web.process.pid


def test_a_disconnected_guest_approves_nothing(project):
    """The person who asked is gone; the request stays open for the owner and is not taken as answered."""
    owner, session = started(project)
    owner.reply = lambda request: None
    guest = project.editor()
    guest.call("session/load", sessionId=session, cwd=str(project.workspace), mcpServers=[])
    guest.reply = lambda request: None
    project.script(tool("write", file="made.txt", content="x"), {"content": "written"})
    guest.begin(session, "write it")
    asked = owner.until(lambda m: m.get("method") == REQUEST)
    guest.until(lambda m: m.get("method") == REQUEST)
    guest.stop()
    time.sleep(1)
    assert not (project.workspace / "made.txt").exists()
    owner.send({"id": asked["id"], **allow()})
    wait_for((project.workspace / "made.txt").exists, "the owner's approval did not count")


# wright -p


def test_prompt_goes_to_the_running_session_and_prints_that_turn(project):
    editor, session = started(project)
    project.script(
        {"content": "The editor's own answer.", "hold": "go", "when": "from the editor"},
        {"content": "The answer for the script.", "when": "from the script"},
    )
    running = editor.begin(session, "from the editor")
    wait_for(lambda: "The editor's own" in editor.text(), "the editor's turn did not start")
    once = project.once("from the script", "--resume", session, "--output", "json")
    editor.until(lambda m: "from the script" in str(m.get("params")), "the script's message in the editor")
    project.release("go")
    output, errors = once.communicate(timeout=TIMEOUT)
    assert once.returncode == 0, errors
    result = json.loads(output)
    assert (result["answer"], result["session_id"], result["status"]) == (
        "The answer for the script.", session, "completed",
    )
    assert "acp" in errors
    assert editor.response(running)["result"]["stopReason"] == "end_turn"
    wait_for(lambda: "The answer for the script." in editor.text(), "the editor missed the script's turn")


def test_prompt_refuses_settings_of_someone_elses_session(project):
    editor, session = started(project)
    for option in (("--permission-mode", "bypass"), ("--model", "other-model"), ("--max-steps", "3")):
        code, output, errors = project.run_once("do it", "--resume", session, *option)
        assert (code, output) == (1, "")
        assert option[0] in errors and "--fork-session" in errors
    assert len(project.model_requests()) == 1

    project.script({"content": "From the copy."})
    code, output, _errors = project.run_once(
        "do it", "--resume", session, "--fork-session", "--permission-mode", "bypass", "--output", "json",
    )
    copy = json.loads(output)
    assert (code, copy["answer"]) == (0, "From the copy.") and copy["session_id"] != session
    assert "the first question" in str(project.model_requests()[-1]["messages"])
    assert "From the copy." not in editor.text()


def test_prompt_reports_a_session_that_stopped_under_it(project):
    editor, session = started(project)
    project.script({"content": "As far as it came", **tool("ls", path=".")}, {"content": "", "hold": "never"})
    once = project.once("a long one", "--resume", session, "--output", "stream-json")
    # Killed only when the run itself has the text: the editor may get it first.
    lines = iter(once.stdout.readline, "")
    assert any("As far as it came" in line for line in lines), "the run never got the text"
    editor.process.kill()
    output, _ = once.communicate(timeout=TIMEOUT)
    result = json.loads(output.splitlines()[-1])
    assert (once.returncode, result["status"]) == (1, "failed")
    assert "As far as it came" in result["answer"]
    assert "has stopped" in result["error"]


def test_an_editor_joins_a_running_prompt(project):
    """A ``-p`` run owns its session like any other process."""
    project.script({"content": "Working on the script's task.", "hold": "go"})
    once = project.once("the task", "--output", "json")
    wait_for(lambda: len(project.model_requests()) == 1, "the run did not start")
    [record] = (project.root / "home").glob("projects/*/live/*.json")
    assert json.loads(record.read_text())["interface"] == "-p"
    editor = project.editor()
    editor.call("session/load", sessionId=record.stem, cwd=str(project.workspace), mcpServers=[])
    wait_for(lambda: "Working on the script" in editor.text(), "the editor did not see the running turn")
    assert editor.text("user_message_chunk") == "the task"
    project.release("go")
    output, errors = once.communicate(timeout=TIMEOUT)
    assert once.returncode == 0, errors
    assert json.loads(output)["answer"] == "Working on the script's task."
    # The run is over; the editor goes on with the session.
    project.wait_for_owner(record.stem, editor.process.pid)
    project.script({"content": "The editor took it."})
    assert editor.prompt(record.stem, "and now")["result"]["stopReason"] == "end_turn"


@pytest.mark.skipif(sys.platform == "win32", reason="the command is for bash")
def test_an_editor_joins_in_the_middle_of_a_command(project):
    """It gets the turns before, then the running one: what was said, the command still at work, and the rest as it comes."""
    first, session = started(project)
    first.reply = lambda request: allow()
    command = "echo begun; while [ ! -e enough ]; do sleep 0.1; done; echo over"
    project.script({"content": "Let me look.", **tool("shell", command=command, timeout=50)}, {"content": "All done."})
    request = first.begin(session, "the second question")
    wait_for(lambda: "begun" in json.dumps(first.call_state("call-1").get("content")), "the command did not start")

    second = project.editor()
    second.call("session/load", sessionId=session, cwd=str(project.workspace), mcpServers=[])
    wait_for(lambda: "begun" in json.dumps(second.call_state("call-1").get("content")), "the second editor missed the output")
    assert second.call_state("call-1")["status"] == "in_progress"
    assert second.text("user_message_chunk") == "the first questionthe second question"
    (project.workspace / "enough").touch()
    assert first.response(request)["result"]["stopReason"] == "end_turn"
    wait_for(lambda: "All done." in second.text(), "the second editor missed the end")
    assert second.call_state("call-1")["status"] == "completed"
    for text in ("The first answer.", "Let me look.", "All done."):
        assert second.text().count(text) == 1
    said = {item["content"]["text"][:3]: item["messageId"] for item in second.updates("agent_message_chunk")}
    assert said["Let"] != said["All"]


# Scheduled tasks


def schedules(web) -> str:
    return f"/workspaces/{web.get('/project')['project_id']}/schedules"


def schedule(web, name: str, seconds: float = 0) -> str:
    return web.post(
        schedules(web), name=name, prompt=f"scheduled {name}",
        trigger={"type": "once", "run_at": time.time() + seconds},
    )["id"]


def job_runs(web) -> dict[str, list[str]]:
    rows = web.get(schedules(web))
    return {
        row["name"]: [run["status"] for run in web.get(f"{schedules(web)}/{row['id']}/runs")]
        for row in rows
    }


@pytest.mark.parametrize("how", ["exit", "kill"])
def test_scheduled_tasks_move_to_a_surviving_process(project, how):
    first = project.web()
    a = first.post("/sessions")["session"]["session_id"]
    second = project.web()
    second.post("/sessions")

    project.script({"content": "hello"})  # so that the session is on disk
    page = first.page(a)
    page.ask("hello")
    page.wait_for("turn.completed")

    # Whoever holds the lock runs the tasks of the project, each exactly once.
    project.script({"content": "done", "when": "scheduled one"}, {"content": "done", "when": "scheduled two"})
    schedule(first, "one")
    schedule(second, "two")
    wait_for(lambda: job_runs(first) == {"one": ["completed"], "two": ["completed"]}, "a task did not run")

    # A task that is running in the holder is not a leftover to a process that starts now.
    project.script({"content": "slow", "when": "scheduled long", "hold": "long"})
    schedule(first, "long")
    wait_for(lambda: job_runs(first)["long"] == ["running"], "the long task did not start")
    third = project.web()
    third.post("/sessions")
    time.sleep(2)
    assert job_runs(first)["long"] == ["running"]
    third.kill()

    if how == "kill":
        first.kill()
    else:
        project.release("long")
        wait_for(lambda: job_runs(first)["long"] == ["completed"], "the long task did not end")
        first.process.terminate()
        first.process.wait(20)
    project.script({"content": "done", "when": "scheduled after"})
    schedule(second, "after")
    wait_for(lambda: job_runs(second)["after"] == ["completed"], "nobody took the scheduled tasks over")
    asked = [str(item["messages"]) for item in project.model_requests()]
    assert [sum(f"scheduled {name}" in text for text in asked) for name in ("one", "two", "after")] == [1, 1, 1]
    if how == "kill":
        assert job_runs(second)["long"] == ["unknown"]


def test_scheduled_tasks_need_no_open_session(project):
    project.script({"content": "The first answer.", "when": "scheduled now"})
    first = project.web()
    now = schedule(first, "now")
    wait_for(lambda: job_runs(first) == {"now": ["completed"]}, "nothing ran without a session")
    assert first.get(f"{schedules(first)}/{now}/runs")[0]["result"] == "The first answer."

    # What was changed on the page is what runs, also after a restart.
    later = schedule(first, "later", 3600)
    first.post(f"{schedules(first)}/{later}/pause")
    first.post(
        f"{schedules(first)}/{later}/update", name="changed", prompt="scheduled changed",
        trigger={"type": "once", "run_at": time.time() + 7200},
    )
    first.post(f"{schedules(first)}/{later}/resume")
    first.process.terminate()
    first.process.wait(20)
    # It comes due while nothing runs; before, the first process could still take it and be stopped in it.
    [database] = (project.root / "home").glob("projects/*/tasks.sqlite3")
    with contextlib.closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("UPDATE automations SET next_run_at = 1 WHERE id = ?", (later,))
    project.script({"content": "done", "when": "scheduled changed"})
    second = project.web()
    wait_for(lambda: job_runs(second).get("changed") == ["completed"], "the task was forgotten after a restart")



@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends a process without telling it")
def test_a_headless_host_ends_in_order_when_it_is_terminated(project):
    web = project.web()
    kept = schedule(web, "kept", 3600)
    web.process.terminate()
    web.process.wait(20)

    host = subprocess.Popen(
        [sys.executable, "-m", "wright.main", "--ui", "headless"], env=project.env, cwd=project.workspace,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        assert any("host running" in line for line in host.stdout)
        host.send_signal(signal.SIGTERM)
        output, _ = host.communicate(timeout=20)
    finally:
        host.kill()
    assert (host.returncode, "Traceback" in output) == (0, False), output
    after = project.web()
    assert [row["id"] for row in after.get(schedules(after))] == [kept]


# Versions, sockets and leftovers

_OTHER_VERSION = (
    "import sys, wright.domain.gateway.session_links as links\n"
    "links.LINK_PROTOCOL = 99\n"
    "sys.argv = ['wright', *sys.argv[1:]]\n"
    "from wright.main import main\n"
    "main()\n"
)


def test_two_versions_refuse_each_other_and_say_what_to_do(project):
    editor, session = started(project)
    newer = subprocess.run(
        [sys.executable, "-c", _OTHER_VERSION, "-p", "hello", "--resume", session],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, env=project.env, cwd=project.workspace, timeout=TIMEOUT,
    )
    assert newer.returncode == 1 and newer.stdout == ""
    assert "another version" in newer.stderr and str(editor.process.pid) in newer.stderr
    assert "--fork-session" in newer.stderr

    # The other direction, where only the connection tells: this version asks one that speaks another.
    project.script({"content": "Slow.", "hold": "go"})
    process = subprocess.Popen(
        [sys.executable, "-c", _OTHER_VERSION, "-p", "work", "--output", "json"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        env=project.env, cwd=project.workspace,
    )
    try:
        def records() -> list[Path]:
            return [path for path in (project.root / "home").glob("projects/*/live/*.json") if path.stem != session]

        wait_for(records, "the other version did not start")
        code, output, errors = project.run_once("hello", "--resume", records()[0].stem)
        assert (code, output) == (1, "") and "another version" in errors
        project.release("go")
        assert json.loads(process.communicate(timeout=TIMEOUT)[0])["answer"] == "Slow."
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(10)


@pytest.mark.skipif(sys.platform == "win32", reason="Unix sockets")
def test_socket_is_private_and_leftovers_are_cleaned_up(project):
    editor, session = started(project)
    owner = project.owner(session)
    address = Path(owner["address"])
    record = next((project.root / "home").glob(f"projects/*/live/{session}.json"))
    assert stat.S_ISSOCK(address.stat().st_mode)
    assert [stat.S_IMODE(path.stat().st_mode) for path in (address.parent, address, record)] == [0o700, 0o600, 0o600]
    assert owner["token"] not in editor.log.read_text()

    # Without the token nothing is told, whoever connects.
    with socket.socket(socket.AF_UNIX) as stranger:
        stranger.connect(str(address))
        stranger.settimeout(10)
        hello = json.dumps({"protocol": owner["protocol"], "session_id": session, "token": "guess"}).encode()
        stranger.sendall(len(hello).to_bytes(4, "big") + hello)
        size = int.from_bytes(stranger.recv(4), "big")
        assert json.loads(stranger.recv(size))["refused"] == "closed"

    editor.process.kill()
    editor.process.wait(10)
    assert address.exists() and record.exists()  # what a crash leaves
    again = project.editor()
    again.call("session/load", sessionId=session, cwd=str(project.workspace), mcpServers=[])
    assert project.owner(session)["pid"] == again.process.pid
    assert not address.exists()
    again.disconnect()
    assert not record.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="stops the owner with a signal")
def test_an_owner_that_does_not_answer_is_named(project):
    editor, session = started(project)
    os.kill(editor.process.pid, signal.SIGSTOP)
    try:
        code, output, errors = project.run_once("hello", "--resume", session)
    finally:
        os.kill(editor.process.pid, signal.SIGCONT)
    assert (code, output) == (1, "")
    assert str(editor.process.pid) in errors and "--fork-session" in errors


# Files that several processes write


def test_many_processes_at_once_lose_nothing(project):
    """Processes with a session each, all in one folder, each writing a file through an approval."""
    editors: list[Client] = [project.editor() for _ in range(4)]
    sessions = [editor.new_session() for editor in editors]
    project.script(*(
        reply for number in range(4) for reply in (
            {**tool("write", f"w{number}", file=f"file-{number}.txt", content=f"content {number}"), "when": f"write number {number}"},
            {"content": f"wrote {number}", "when": f"write number {number}"},
        )
    ))

    def remember(request: dict) -> dict:
        options = [option["optionId"] for option in request["params"]["options"]]
        return allow(next((item for item in options if "conversation" in item or "session" in item), "allow_once"))

    for editor in editors:
        editor.reply = remember
    waiting = [
        editor.begin(session, f"write number {number}")
        for number, (editor, session) in enumerate(zip(editors, sessions, strict=True))
    ]
    results: list = [None] * 4

    def finish(number: int) -> None:
        results[number] = editors[number].response(waiting[number])["result"]["stopReason"]

    threads = [threading.Thread(target=finish, args=(number,)) for number in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(TIMEOUT)
    assert results == ["end_turn"] * 4
    for editor in editors:
        editor.disconnect()

    # Everything is there for the next process: files, conversations and what each may do.
    reader = project.web()
    assert {item["session_id"] for item in reader.get("/sessions")} >= set(sessions)
    for number, session in enumerate(sessions):
        assert (project.workspace / f"file-{number}.txt").read_text() == f"content {number}"
        opened = reader.post("/sessions", resume=session)
        assert f"wrote {number}" in str(opened["history"])
        review = reader.get(f"/sessions/{session}/review")
        assert f"file-{number}.txt" in str(review)
        assert not any(f"file-{other}.txt" in str(review) for other in range(4) if other != number)
        reader.post(f"/sessions/{session}/close")
