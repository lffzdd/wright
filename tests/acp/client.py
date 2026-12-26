"""A small ACP client that drives a real ``wright --ui acp`` process over pipes."""

from __future__ import annotations

import json
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from tests.paths import direct_python

TIMEOUT = 60.0


def allow(option_id: str = "allow_once") -> dict:
    return {"result": {"outcome": {"outcome": "selected", "optionId": option_id}}}


class Client:
    def __init__(self, workspace: Path, env: dict[str, str], log: Path, *arguments: str) -> None:
        self.workspace = workspace
        self.log = log
        python, env = direct_python(env)
        with log.open("ab") as stderr:
            self.process = subprocess.Popen(
                [python, "-m", "wright.main", "--ui", "acp", *arguments],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr, env=env, cwd=workspace,
            )
        self.messages: list[dict] = []
        self.not_protocol: list[bytes] = []
        # Answers a request of the agent; None leaves it unanswered.
        self.reply: Callable[[dict], dict | None] = lambda request: allow()
        self._changed = threading.Condition()
        self._next_id = 0
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        assert self.process.stdout is not None
        for line in self.process.stdout:
            try:
                message = json.loads(line)
                assert message["jsonrpc"] == "2.0"
            except (ValueError, KeyError, TypeError, AssertionError):
                self.not_protocol.append(line)
                continue
            with self._changed:
                self.messages.append(message)
                self._changed.notify_all()
            if "method" in message and "id" in message:
                answer = self.reply(message)
                if answer is not None:
                    self.send({"id": message["id"], **answer})

    def send_raw(self, data: bytes) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(data)
        self.process.stdin.flush()

    def send(self, message: dict) -> None:
        self.send_raw(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")

    def request(self, method: str, **params: Any) -> int:
        self._next_id += 1
        self.send({"id": self._next_id, "method": method, "params": params})
        return self._next_id

    def notify(self, method: str, **params: Any) -> None:
        self.send({"method": method, "params": params})

    def until(self, found: Callable[[dict], bool], what: str = "message") -> dict:
        deadline = time.monotonic() + TIMEOUT
        with self._changed:
            while True:
                match = next((message for message in self.messages if found(message)), None)
                if match is not None:
                    return match
                if not self._changed.wait(deadline - time.monotonic()):
                    raise AssertionError(f"no {what}; got {self.messages[-5:]}\n{self.log.read_text()[-3000:]}")

    def response(self, request_id: int | None) -> dict:
        return self.until(
            lambda message: "method" not in message and message.get("id") == request_id, f"response to {request_id}",
        )

    def call(self, method: str, **params: Any) -> Any:
        response = self.response(self.request(method, **params))
        assert "error" not in response, response
        return response["result"]

    def error(self, method: str, **params: Any) -> dict:
        return self.response(self.request(method, **params))["error"]

    def start(self, **capabilities: Any) -> dict:
        return self.call("initialize", protocolVersion=1, clientCapabilities=capabilities)

    def new_session(self, **params: Any) -> str:
        return self.call("session/new", cwd=str(self.workspace), mcpServers=[], **params)["sessionId"]

    def begin(self, session: str, text: str) -> int:
        return self.request("session/prompt", sessionId=session, prompt=[{"type": "text", "text": text}])

    def prompt(self, session: str, text: str) -> dict:
        return self.response(self.begin(session, text))

    def updates(self, kind: str = "") -> list[dict]:
        with self._changed:
            updates = [m["params"]["update"] for m in self.messages if m.get("method") == "session/update"]
        return [update for update in updates if not kind or update["sessionUpdate"] == kind]

    def text(self, kind: str = "agent_message_chunk") -> str:
        return "".join(update["content"].get("text", "") for update in self.updates(kind))

    def pictures(self) -> list[dict]:
        return [u["content"] for u in self.updates("user_message_chunk") if u["content"]["type"] == "image"]

    def asked(self, method: str = "session/request_permission") -> list[dict]:
        with self._changed:
            return [message["params"] for message in self.messages if message.get("method") == method]

    def call_state(self, call_id: str) -> dict:
        """One tool call with every update applied, as an editor would show it."""
        state: dict = {}
        for update in [*self.updates("tool_call"), *self.updates("tool_call_update")]:
            if update["toolCallId"] == call_id:
                state.update(update)
        return state

    def disconnect(self) -> int:
        assert self.process.stdin is not None
        self.process.stdin.close()
        return self.process.wait(20)

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(10)
        self._reader.join(5)
        for stream in (self.process.stdin, self.process.stdout):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass
