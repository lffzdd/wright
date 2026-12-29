"""The console as the desktop app starts it, with real processes: it ends with the app, or goes on without it."""

from __future__ import annotations

import subprocess
import sys
import threading

import pytest

from .test_background_console import ask, console, says, sign_in


class App:
    """The end of the line that the app holds."""

    def __init__(self, project, *arguments: str) -> None:
        self.process = subprocess.Popen(
            [sys.executable, "-m", "wright.main", "--ui", "web", "--no-open", "--desktop", *arguments],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            env=project.env, cwd=project.root,
        )
        project.started.append(self)
        self.address = next(line for line in self.process.stdout if line.startswith("Wright Web: "))
        threading.Thread(target=self.process.stdout.read, daemon=True).start()

    def leave(self) -> None:
        self.process.stdin.write("leave\n")
        self.process.stdin.close()

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(10)


def _records(project) -> list:
    return list((project.root / "home").rglob("background/[!.]*.json"))


def start(project) -> App:
    return App(project, "--workspace", str(project.workspace), "--execution-mode", "host")


def test_a_folder_is_asked_for_before_there_is_a_project(project):
    code, output = project.command("--ui", "web", "--no-open", "--desktop")
    assert code == 3, output


def test_the_console_ends_when_the_app_is_gone(project):
    app = start(project)
    client = sign_in(app.address)
    project.script({"content": "Never finished.", "hold": "never"})
    session = ask(client, "a long question")
    project.wait_until(lambda: says(client, session, "Never finished."), "it does not answer")
    app.process.stdin.close()  # also what the system does when the app is killed
    assert app.process.wait(30) == 0
    assert not list((project.root / "home").rglob("live/*.json"))


def test_the_app_is_told_what_runs_and_what_happened(project):
    app = start(project)
    client = sign_in(app.address)
    assert client.post("/desktop/look").json() == {"sessions": [], "notices": [], "language": "en"}
    project.script({"content": "Begun.", "hold": "go"})
    session = ask(client, "a long question")

    def look() -> dict:
        return client.post("/desktop/look").json()

    project.wait_until(lambda: [item["state"] for item in look()["sessions"]] == ["working"], "it is not told of")
    [running] = look()["sessions"]
    assert running["own"] and running["session_id"] == session and running["title"] == "a long question"
    project.release("go")
    told: list = []
    project.wait_until(lambda: told.extend(look()["notices"]) or told, "the end is not told")
    assert [(item["title"], item["session"]) for item in told] == [("a long question", session)]
    client.cookies.clear()
    assert client.post("/desktop/look").status_code == 401


@pytest.mark.skipif(sys.platform == "win32", reason="not available on Windows yet")
def test_work_goes_on_without_the_app_and_the_next_one_joins_it(project):
    app = start(project)
    client = sign_in(app.address)
    project.script({"content": "Begun.", "hold": "go"})
    session = ask(client, "a long question")
    project.wait_until(lambda: says(client, session, "Begun."), "it does not answer")
    app.leave()
    project.wait_until(lambda: _records(project) and console(project)["working"], "it is not on record")
    assert app.process.poll() is None and not console(project)["resident"]

    again = App(project)
    assert again.process.wait(20) == 0
    joined = sign_in(again.address)
    assert says(joined, session, "Begun.")
    project.release("go")
    project.wait_until(
        lambda: joined.get(f"/sessions/{session}/snapshot").json()["session"]["execution"] == "idle", "it stopped")
    assert project.command("background", "stop")[0] == 0
    assert app.process.wait(30) == 0
