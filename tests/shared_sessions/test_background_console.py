"""The console and the schedules without a window, with real processes."""

from __future__ import annotations

import getpass
import json
import os
import re
import signal
import sys
import time
from pathlib import Path

import httpx
import pytest

from .test_terminals import first_session, leave

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="not available on Windows yet")


def sign_in(address: str) -> httpx.Client:
    url, token = re.search(r"(http://127\.0\.0\.1:\d+)/#bootstrap=([\w-]{43})", address).groups()
    client = httpx.Client(base_url=f"{url}/api/v1", timeout=30, headers={"Origin": url}, trust_env=False)
    client.post("/auth/exchange", json={"token": token}).raise_for_status()
    return client


def console(project) -> dict:
    records = [json.loads(path.read_text()) for path in (project.root / "home").rglob("background/[!.]*.json")]
    [found] = [record for record in records if record["kind"] == "console"]
    return found


def start(project) -> httpx.Client:
    code, output = project.command("background", "start")
    assert code == 0, output
    return sign_in(output)


def ask(client: httpx.Client, prompt: str, **fields) -> str:
    """Send a prompt to a new session of the project the console was started in."""
    answer = client.post("/sessions", json={"prompt": prompt, "command_id": os.urandom(8).hex(), **fields})
    assert answer.is_success, answer.text
    return answer.json()["session"]["session_id"]


def says(client: httpx.Client, session: str, text: str) -> bool:
    return text in client.get(f"/sessions/{session}/snapshot").text


def test_the_console_of_a_closed_terminal_serves_on(project):
    terminal = project.terminal("web", "--no-open")
    terminal.wait_for("#bootstrap=")
    terminal.wait_for("You can close this terminal")
    client = sign_in(re.sub(r"\s", "", terminal.output))
    project.script({"content": "Begun.", "hold": "go"})
    session = ask(client, "a long question")
    project.wait_until(lambda: says(client, session, "Begun."), "it does not answer")
    terminal.close_window()
    project.release("go")
    project.wait_until(lambda: client.get(f"/sessions/{session}/snapshot").json()["session"]["execution"] == "idle", "it stopped")
    assert not console(project)["resident"]

    # The same command shows that console again, with what was asked for.
    project.script({"content": "The second answer."})
    again = project.terminal("web", "--no-open", "and another question")
    again.wait_for("already runs in the background")
    assert again.process.wait(20) == 0
    joined = sign_in(re.sub(r"\s", "", again.output))
    [other] = {item["session_id"] for item in joined.get("/sessions").json()} - {session}
    project.wait_until(lambda: says(joined, other, "The second answer."), "the question did not arrive")
    # Ending it ends it for good.
    assert project.command("background", "stop")[0] == 0
    assert project.background_pids() == []


def test_a_console_nobody_needs_ends(project, monkeypatch):
    from wright.interfaces.background import console as module

    class Manager:
        def __init__(self):
            self.working = [{"project_root": "/p", "session_id": "s"}]

        def working_sessions(self):
            return self.working

        def has_schedules(self):
            return False

    monkeypatch.setattr(module, "_POLL_SECONDS", 0.02)
    monkeypatch.setenv("WRIGHT_HOME", str(project.root / "own"))
    ended: list = []
    manager = Manager()
    keeper = module.ConsoleKeeper(
        manager, project.root, "http://127.0.0.1:1/#bootstrap=x", in_use=lambda: False, end=lambda: ended.append(1),
        unused_seconds=0.1,
    )
    keeper.begin()
    time.sleep(0.4)
    assert not ended and module.BackgroundHost and keeper._host.record.working[0]["session_id"] == "s"
    manager.working = []
    project.wait_until(lambda: ended, "it stays")
    keeper.close()
    assert not list((project.root / "own").rglob("background/*.json"))


def test_a_crash_is_recovered_from(project):
    client = start(project)
    assert console(project)["resident"]
    project.script({"content": "Half of it.", "hold": "never", "when": "a long question"},
                   {"content": "The waiting one is answered.", "when": "waits its turn"})
    session = ask(client, "a long question")
    project.wait_until(lambda: says(client, session, "Half of it."), "it does not answer")
    sent = client.post(f"/sessions/{session}/turns", json={"prompt": "this waits its turn", "command_id": "c-2"})
    assert sent.is_success, sent.text
    before = console(project)
    project.wait_until(lambda: console(project)["working"], "its work is not on record")
    os.kill(before["pid"], signal.SIGKILL)

    def back() -> bool:
        records = [json.loads(path.read_text()) for path in (project.root / "home").rglob("background/[!.]*.json")]
        return any(record["pid"] != before["pid"] and record["url"] for record in records)

    project.wait_until(back, "it did not come back")
    client = sign_in(console(project)["url"])
    # Without anyone opening the session: the turn that was cut off is not run again, the message after it is.
    project.wait_until(lambda: "The waiting one is answered." in project.checkpoint(session), "the queue did not go on")
    assert sum("a long question" in str(item["messages"][-1]) for item in project.model_requests()) == 1
    assert project.command("background", "stop")[0] == 0
    assert project.background_pids() == []


def test_schedules_run_without_a_window(project):
    terminal = project.terminal("cli")
    first_session(project, terminal)
    client = start(project)
    [listed] = client.get("/workspaces").json()["projects"]
    made = client.post(f"/workspaces/{listed['project_id']}/schedules", json={
        "name": "later", "prompt": "the planned work", "trigger": {"type": "once", "run_at": time.time() + 6},
    })
    assert made.is_success, made.text
    client.close()
    assert project.command("background", "stop")[0] == 0
    # Stopped by hand it stays off; started again, or by whoever leaves last, it runs what is due.
    leave(terminal)
    assert project.background_pids() == []
    project.script({"content": "The planned work is done."})
    start(project).close()
    project.wait_until(
        lambda: any("the planned work" in str(item["messages"]) for item in project.model_requests()), "the schedule did not run",
    )


def test_an_older_console_is_replaced_once_it_is_idle(project):
    start(project).close()
    first = console(project)
    [path] = (project.root / "home").rglob("background/[!.]*.json")
    path.write_text(json.dumps({**first, "version": "0.0.1", "working": [{"project_root": first["project_root"], "session_id": "x"}]}))
    code, output = project.command("background", "start")
    assert code == 0 and "still runs Wright 0.0.1" in output and console(project)["pid"] == first["pid"]
    [path] = (project.root / "home").rglob("background/[!.]*.json")
    path.write_text(json.dumps({**first, "version": "0.0.1"}))
    code, output = project.command("background", "start")
    assert code == 0 and "still runs" not in output and console(project)["pid"] != first["pid"]


def test_the_page_controls_the_console_and_the_start_at_login(project):
    person = project.root / "person"  # or it writes to whoever runs the tests
    person.mkdir()
    project.env["HOME"] = str(person)
    client = start(project)
    view = client.get("/settings/background").json()
    assert view == {"available": True, "running": True, "serves_this_page": True, "at_login": False}
    assert client.put("/settings/background", json={"at_login": True}).json()["at_login"]
    code, output = project.command("background")
    # Some machines, GitHub's among them, run a person's services without a login.
    lingers = sys.platform == "linux" and (Path("/var/lib/systemd/linger") / getpass.getuser()).exists()
    assert code == 0 and ("It starts with the system." if lingers else "It starts when you log in.") in output
    assert [path for path in person.rglob("*") if "wright" in path.name]
    assert not client.put("/settings/background", json={"at_login": False}).json()["at_login"]
    client.put("/settings/background", json={"running": False}).raise_for_status()
    project.wait_until(lambda: not project.background_pids(), "it still runs")
