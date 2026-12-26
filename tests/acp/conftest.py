from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from wright.infrastructure.ipc.unix import short_directory

from .client import Client

FAKE_MODEL = Path(__file__).parents[1] / "e2e_web" / "fake_llm.py"


class Setup:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.workspace = root / "project"
        self.workspace.mkdir()
        self.queue = root / "queue.json"
        self.requests = root / "requests.jsonl"
        self.queue.write_text("[]")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        home = root / "home"
        (home / "cache" / "models").mkdir(parents=True)
        (home / "providers.json").write_text(json.dumps(
            {"providers": {"fake": {"name": "Fake", "base_url": f"http://127.0.0.1:{port}/v1"}}}
        ))
        # These tests answer approvals; the shipped mode asks for few of them.
        (home / "permission_settings.json").write_text(json.dumps({"version": 2, "mode": "default"}))
        (home / "cache" / "models" / "fake.json").write_text(json.dumps(
            {"models": ["fake-model", "other-model", "gpt-5"], "fetched_at": time.time(), "error": ""}
        ))
        self.env = {
            **os.environ, "WRIGHT_HOME": str(home), "FAKE_API_KEY": "sk-test", "OPENAI_MODEL": "fake-model",
            "WRIGHT_AUTO_TITLE": "0", "WRIGHT_LANGUAGE": "en",
        }
        self.model = subprocess.Popen(
            [sys.executable, str(FAKE_MODEL), str(port)],
            env={**os.environ, "FAKE_LLM_QUEUE": str(self.queue), "FAKE_LLM_LOG": str(self.requests)},
        )
        self.clients: list[Client] = []
        try:
            self._wait_for_model(port)
        except BaseException:
            self.stop()
            raise

    @staticmethod
    def _wait_for_model(port: int) -> None:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                socket.create_connection(("127.0.0.1", port), 1).close()
                return
            except OSError:
                time.sleep(0.05)
        raise AssertionError("the scripted model did not start")

    def stop(self) -> None:
        for client in self.clients:
            client.stop()
        self.model.terminate()
        self.model.wait(10)
        if sys.platform != "win32":  # killed processes leave their sockets
            shutil.rmtree(short_directory(Path(self.env["WRIGHT_HOME"]).resolve()), ignore_errors=True)

    def script(self, *replies: dict) -> None:
        self.queue.write_text(json.dumps(replies))

    def client(self, *arguments: str) -> Client:
        # Host execution makes every command ask, whatever sandbox the machine has.
        client = Client(self.workspace, self.env, self.root / "stderr.log", "--execution-mode", "host", *arguments)
        self.clients.append(client)
        return client


@pytest.fixture
def acp(tmp_path):
    setup = Setup(tmp_path)
    try:
        yield setup
        for client in setup.clients:
            assert client.not_protocol == []
    finally:
        setup.stop()
