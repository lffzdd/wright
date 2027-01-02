"""Real browser against a real `wright --ui web` and a scripted model.

These tests start processes and a headless Chromium, so they only run when
asked: ``WRIGHT_E2E_WEB=1 uv run --group e2e pytest tests/e2e_web`` (install
the browser once with ``uv run --group e2e playwright install chromium``).
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

HERE = Path(__file__).parent

ENABLED = os.environ.get("WRIGHT_E2E_WEB") == "1"


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def tool_call(call_id: str, name: str, arguments: dict | str) -> dict:
    return {"id": call_id, "name": name, "arguments": arguments if isinstance(arguments, str) else json.dumps(arguments)}


class WebServer:
    """The `wright --ui web` process; restarting it keeps the port and the saved sessions."""

    def __init__(self, root: Path, workspace: Path) -> None:
        self.log = root / "web.log"
        self.port = _free_port()
        self.command = [
            sys.executable, "-m", "wright.main", "--ui", "web", "--no-open",
            "--web-port", str(self.port), "--workspace", str(workspace),
        ]
        self.env = {**os.environ, "FAKE_API_KEY": "sk-e2e", "OPENAI_MODEL": "fake-model",
                    "WRIGHT_HOME": str(root / "home"),
                    "WRIGHT_KEY_STORAGE": "file",  # never the keychain of whoever runs this
                    # The console's terminals start this one: a personal zsh theme can take seconds to be ready.
                    "SHELL": "/bin/sh"}
        self.process: subprocess.Popen | None = None

    def start(self) -> str:
        """Start the server and return the sign-in URL it prints."""
        with self.log.open("w") as output:
            self.process = subprocess.Popen(self.command, env=self.env, stdout=output, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if match := re.search(r"Wright Web: (\S+)", self.log.read_text()):
                return match.group(1)
            time.sleep(0.2)
        raise AssertionError(self.log.read_text())

    def stop(self) -> None:
        if self.process is not None:
            self.process.terminate()
            self.process.wait(timeout=10)
            self.process = None


@dataclass
class Stack:
    url: str
    root: Path
    workspace: Path
    queue_file: Path
    web: WebServer

    @property
    def base(self) -> str:
        return self.url.split("#", 1)[0]

    def script(self, replies: list[dict]) -> None:
        """Replace whatever the model will answer next."""
        self.queue_file.write_text(json.dumps(replies))

    def release(self, name: str) -> None:
        """Let a reply scripted with ``hold`` finish."""
        (self.root / name).touch()

    def restart_web(self) -> None:
        self.web.stop()
        self.url = self.web.start()


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    root = tmp_path_factory.mktemp("wright-e2e")
    workspace = root / "ws"
    (workspace / "src").mkdir(parents=True)
    (workspace / "hello.txt").write_text("hello from the workspace\n")
    (workspace / "src" / "calc.py").write_text("def add(a, b):\n    return a - b\n")
    subprocess.run(["git", "init", "-q"], cwd=workspace, check=True)
    subprocess.run(["git", "add", "-A"], cwd=workspace, check=True)
    subprocess.run(["git", "-c", "user.email=e2e@test", "-c", "user.name=e2e", "commit", "-qm", "init"], cwd=workspace, check=True)
    queue = root / "queue.json"
    queue.write_text("[]")
    llm_port = _free_port()
    env = {**os.environ, "FAKE_LLM_QUEUE": str(queue), "FAKE_LLM_LOG": str(root / "requests.jsonl")}
    model = subprocess.Popen([sys.executable, str(HERE / "fake_llm.py"), str(llm_port)], env=env)
    # The fake endpoint is a user provider that lists fake-model.
    home = root / "home"
    (home / "cache" / "models").mkdir(parents=True)
    # These tests answer approvals; the shipped mode asks for few of them.
    (home / "permission_settings.json").write_text(json.dumps({"version": 2, "mode": "default"}))
    (home / "providers.json").write_text(json.dumps(
        {"providers": {"fake": {"name": "Fake", "base_url": f"http://127.0.0.1:{llm_port}/v1"}}}
    ))
    (home / "cache" / "models" / "fake.json").write_text(json.dumps(
        {"models": ["fake-model"], "fetched_at": time.time(), "error": ""}
    ))
    web = WebServer(root, workspace)
    try:
        yield Stack(url=web.start(), root=root, workspace=workspace, queue_file=queue, web=web)
    finally:
        web.stop()
        model.terminate()
        model.wait(timeout=10)


@pytest.fixture(scope="module")
def driver():
    playwright_api = pytest.importorskip("playwright.sync_api")
    with playwright_api.sync_playwright() as started:
        yield started


@pytest.fixture(scope="module")
def page(stack, driver):
    browser = driver.chromium.launch()
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    tab = context.new_page()
    tab.goto(stack.url)
    tab.wait_for_timeout(2000)
    yield tab
    browser.close()


class Console:
    """Small vocabulary for the test bodies."""

    def __init__(self, stack: Stack, page) -> None:
        self.stack = stack
        self.page = page

    def new_task(self) -> None:
        self.page.get_by_role("button", name="New session").first.click()
        self.page.wait_for_timeout(800)

    def send(self, text: str, wait_ms: int = 3500) -> None:
        box = self.page.locator("main").get_by_label("Message Wright", exact=True).first
        box.click()
        box.fill(text)
        self.page.keyboard.press("Enter")
        self.page.wait_for_timeout(wait_ms)

    def timeline(self) -> str:
        return self.page.inner_text("main")

    def sessions(self) -> list[dict]:
        return self.page.request.get(self.stack.base + "api/v1/sessions").json()


@pytest.fixture
def console(stack, page) -> Console:
    stack.script([])
    return Console(stack, page)
