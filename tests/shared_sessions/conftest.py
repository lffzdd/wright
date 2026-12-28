from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from ..acp.client import Client
from ..acp.conftest import Setup
from .web import Web

TIMEOUT = 60.0


class Project(Setup):
    """One project, one home and one scripted model, for as many Wright processes as a test starts."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.started: list = []

    def stop(self) -> None:
        for item in reversed(self.started):
            item.stop()
        for pid in self.background_pids():
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        super().stop()

    def background_pids(self) -> list[int]:
        """The processes that run without a terminal."""
        found = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True).stdout
        parents = dict(tuple(map(int, line.split())) for line in found.splitlines())
        records = [json.loads(path.read_text()) for path in (self.root / "home").rglob("background/[!.]*.json")]
        hosts = [record["pid"] for record in records if record["pid"] in parents]
        # The one that restarts a console goes first, or there would be another console.
        watchers = [parents[record["pid"]] for record in records if record["resident"] and parents.get(record["pid"], 1) != 1]
        return [*watchers, *hosts]

    def command(self, *arguments: str) -> tuple[int, str]:
        done = subprocess.run(
            [sys.executable, "-m", "wright.main", *arguments], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, env=self.env, cwd=self.workspace, timeout=TIMEOUT,
        )
        return done.returncode, done.stdout

    def running(self) -> list[dict]:
        code, output = self.command("background", "list", "--json")
        assert code == 0, output
        return json.loads(output)

    def wait_until(self, condition, what: str) -> None:
        deadline = time.monotonic() + TIMEOUT
        while not condition():
            assert time.monotonic() < deadline, what
            time.sleep(0.1)

    def release(self, name: str) -> None:
        """Let a reply scripted with ``hold`` go on."""
        (self.root / name).touch()

    def terminal(self, ui: str, *arguments: str):
        from .terminal import Terminal  # needs a POSIX terminal

        started = Terminal(ui, self.workspace, self.env, "--execution-mode", "host", *arguments)
        self.started.append(started)
        return started

    def web(self) -> Web:
        started = Web(self.workspace, self.env, self.root / f"web-{len(self.started)}.log")
        self.started.append(started)
        return started

    def editor(self) -> Client:
        client = self.client()
        client.start()
        return client

    def once(self, prompt: str, *arguments: str) -> subprocess.Popen:
        return subprocess.Popen(
            [sys.executable, "-m", "wright.main", "-p", prompt, *arguments],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            env=self.env, cwd=self.workspace,
        )

    def run_once(self, prompt: str, *arguments: str) -> tuple[int, str, str]:
        process = self.once(prompt, *arguments)
        try:
            output, errors = process.communicate(timeout=TIMEOUT)
        finally:
            if process.poll() is None:
                process.kill()
        return process.returncode, output, errors

    # What is on disk

    @property
    def saved(self) -> Path:
        [folder] = (self.root / "home").glob("projects/*/sessions")
        return folder

    def checkpoint(self, session_id: str) -> str:
        """Everything saved of a session, whatever the storage format of the day."""
        parts = [path for path in self.saved.rglob("*") if path.is_file() and session_id in str(path)]
        return "\n".join(path.read_text(errors="replace") for path in sorted(parts))

    def owner(self, session_id: str) -> dict:
        deadline = time.monotonic() + TIMEOUT
        while True:
            for path in (self.root / "home").rglob(f"{session_id}.json"):
                if path.parent.name == "live":
                    with contextlib.suppress(FileNotFoundError):  # it is gone for a moment while the owner changes
                        return json.loads(path.read_text())
            assert time.monotonic() < deadline, "nobody owns the session"
            time.sleep(0.05)

    def wait_for_owner(self, session_id: str, pid: int) -> dict:
        deadline = time.monotonic() + TIMEOUT
        while (owner := self.owner(session_id))["pid"] != pid:
            assert time.monotonic() < deadline, f"process {pid} never took the session; {owner['pid']} has it"
            time.sleep(0.05)
        return owner

    def wait_until_idle(self, session_id: str) -> None:
        """An answer is on the screen a moment before its turn is over."""
        ask = (
            "import sys, time; from pathlib import Path\n"
            "from wright.application.composition.stores import project_session_links\n"
            "from wright.application.session.sharing import ask_summary\n"
            "links = project_session_links(Path.cwd())\n"
            "[owner] = [item for item in links.owners() if item.session_id == sys.argv[1]]\n"
            "while ask_summary(links, owner, timeout=10)['execution'] != 'idle': time.sleep(0.05)\n"
        )
        subprocess.run([sys.executable, "-c", ask, session_id], env=self.env, cwd=self.workspace, timeout=TIMEOUT, check=True)

    def model_requests(self) -> list[dict]:
        if not self.requests.exists():
            return []
        lines = [json.loads(line) for line in self.requests.read_text().splitlines()]
        return [line for line in lines if "_served" not in line and line.get("tools")]


@pytest.fixture
def project(tmp_path):
    setup = Project(tmp_path)
    try:
        yield setup
    finally:
        setup.stop()


def tool(name: str, call_id: str = "call-1", **arguments) -> dict:
    return {"tool_calls": [{"id": call_id, "name": name, "arguments": json.dumps(arguments)}]}
