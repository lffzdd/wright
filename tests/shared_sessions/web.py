"""A real ``wright --ui web`` process and one page of it."""

from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import websockets.sync.client

from tests.paths import direct_python

TIMEOUT = 60.0


class Web:
    def __init__(self, workspace: Path, env: dict[str, str], log: Path) -> None:
        self.log = log
        python, env = direct_python(env)
        with log.open("w") as output:
            self.process = subprocess.Popen(
                [python, "-m", "wright.main", "--ui", "web", "--no-open", "--workspace", str(workspace),
                 "--execution-mode", "host"],
                stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, env=env, cwd=workspace,
            )
        self.pages: list[Page] = []
        try:
            self._sign_in()
        except BaseException:
            self.kill()  # nobody else knows of the process yet
            raise

    def _sign_in(self) -> None:
        log = self.log
        deadline = time.monotonic() + TIMEOUT
        while (found := re.search(r"(http://\S+?)/#bootstrap=(\S+)", log.read_text())) is None:
            assert time.monotonic() < deadline and self.process.poll() is None, log.read_text()
            time.sleep(0.05)
        self.url = found[1]
        self.http = httpx.Client(base_url=f"{self.url}/api/v1", timeout=TIMEOUT, headers={"Origin": self.url})
        self.http.post("/auth/exchange", json={"token": found[2]}).raise_for_status()

    def get(self, path: str) -> Any:
        return self.http.get(path).raise_for_status().json()

    def post(self, path: str, **body: Any) -> Any:
        response = self.http.post(path, json=body)
        assert response.is_success, response.text
        return response.json()

    def snapshot(self, session_id: str) -> dict[str, Any]:
        return self.get(f"/sessions/{session_id}/snapshot")

    def page(self, session_id: str) -> Page:
        page = Page(self, session_id)
        self.pages.append(page)
        return page

    def kill(self) -> None:
        self.process.kill()
        self.process.wait(10)

    def stop(self) -> None:
        for page in self.pages:
            page.close()
        self.http.close()
        if self.process.poll() is None:
            self.kill()


class Page:
    """The event stream of one session, as the console follows it."""

    def __init__(self, web: Web, session_id: str) -> None:
        cookies = "; ".join(f"{name}={value}" for name, value in web.http.cookies.items())
        view = web.snapshot(session_id)
        self._connection = websockets.sync.client.connect(
            f"{web.url.replace('http', 'ws')}/api/v1/sessions/{session_id}/stream"
            f"?stream_id={view['stream_id']}&last_seq={view['last_seq']}",
            additional_headers={"Cookie": cookies}, origin=web.url, max_size=None,
        )
        self.socket = self._connection.__enter__()
        self.frames: list[dict] = []
        self._changed = threading.Condition()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        try:
            while True:
                raw = self.socket.recv()
                with self._changed:
                    self.frames.append(json.loads(raw))
                    self._changed.notify_all()
        except Exception:
            return

    def send(self, kind: str, **fields: Any) -> str:
        command_id = uuid4().hex
        self.socket.send(json.dumps({"type": kind, "command_id": command_id, **fields}))
        return command_id

    def ask(self, prompt: str) -> str:
        return self.send("turn.submit", prompt=prompt)

    def answer(self, request_id: str, answer: Any) -> str:
        return self.send("interaction.respond", request_id=request_id, answer=answer)

    def wait_for(self, kind: str, found=lambda frame: True) -> dict:
        deadline = time.monotonic() + TIMEOUT
        with self._changed:
            while True:
                match = next((item for item in self.frames if item["type"] == kind and found(item)), None)
                if match is not None:
                    return match
                if not self._changed.wait(max(0.0, deadline - time.monotonic())):
                    raise AssertionError(f"no {kind}; got {[item['type'] for item in self.frames[-30:]]}")

    def text(self) -> str:
        with self._changed:
            return "".join(str(item["payload"].get("piece", "")) for item in self.frames if item["type"] == "content.delta")

    def close(self) -> None:
        self._connection.__exit__(None, None, None)
        self._reader.join(5)
