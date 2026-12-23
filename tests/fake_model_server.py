"""A local model endpoint that fails on purpose, for the three protocols.

``FakeModelServer(protocol, [step, ...])`` answers request N with step N and
repeats the last one. A step is what a helper below returns, or any callable
that takes the request handler.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

PROTOCOLS = ("chat", "responses", "messages")
Step = Callable[["_Handler"], None]


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: _Server

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
        owner = self.server.owner
        with owner.lock:
            index = len(owner.requests)
            owner.requests.append(body)
            owner.times.append(time.monotonic())
        step = owner.steps[min(index, len(owner.steps) - 1)]
        try:
            step(self)
        except OSError:  # the client hung up, which some tests want
            owner.hung_up.set()

    def do_GET(self) -> None:
        self.reply(200, {"data": []})

    def reply(self, status: int, body: Any, headers: dict[str, str] | None = None) -> None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def begin_stream(self) -> None:
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("connection", "close")
        self.end_headers()
        self.close_connection = True

    def event(self, payload: Any) -> None:
        text = payload if isinstance(payload, str) else json.dumps(payload)
        name = f"event: {payload['type']}\n" if isinstance(payload, dict) and "type" in payload else ""
        self.wfile.write(f"{name}data: {text}\n\n".encode())
        self.wfile.flush()

    def log_message(self, *_args: Any) -> None:
        pass


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    owner: FakeModelServer

    def handle_error(self, request: Any, client_address: Any) -> None:
        """A client that hangs up is part of the test, not an error to print."""


class FakeModelServer:
    def __init__(self, protocol: str, steps: list[Step]) -> None:
        self.protocol = protocol
        self.steps = steps
        self.requests: list[dict[str, Any]] = []
        self.times: list[float] = []
        self.hung_up = threading.Event()
        self.closing = threading.Event()
        self.lock = threading.Lock()
        self._http = _Server(("127.0.0.1", 0), _Handler)
        self._http.owner = self
        self.url = f"http://127.0.0.1:{self._http.server_address[1]}/v1"

    def __enter__(self) -> FakeModelServer:
        threading.Thread(target=self._http.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.closing.set()
        self._http.shutdown()
        self._http.server_close()


def failure(status: int, message: str = "nope", *, code: str = "", headers: dict[str, str] | None = None) -> Step:
    error = {"message": message, "type": code or "error", "code": code or None}
    return lambda handler: handler.reply(status, {"type": "error", "error": error}, headers)


def raw(status: int, body: bytes, headers: dict[str, str] | None = None) -> Step:
    return lambda handler: handler.reply(status, body, headers)


def drop(handler: _Handler) -> None:
    """Hang up without an answer."""
    handler.close_connection = True


def silent(handler: _Handler) -> None:
    """Take the request and never answer."""
    handler.server.owner.closing.wait(60)


def answer(
    text: str = "", *, call: tuple[str, str] | None = None, call_id: str = "call_1",
    finish: str = "", cut: str = "", pause: float = 0.0,
) -> Step:
    """A streamed reply.

    ``call`` is a tool name and its raw argument text. ``finish`` overrides the
    stop reason in the protocol's own words. ``cut`` stops after the text:
    ``drop`` hangs up, ``hang`` goes quiet with the connection open.
    """

    def step(handler: _Handler) -> None:
        handler.begin_stream()
        encode = {"chat": _chat, "responses": _responses, "messages": _messages}[handler.server.owner.protocol]
        for event in encode(text, call, call_id, finish):
            if event is None:  # everything up to here is the visible part
                if cut == "drop":
                    return
                if cut == "hang":
                    _wait_for_hang_up(handler)
                    return
                time.sleep(pause)
                continue
            handler.event(event)

    return step


def _wait_for_hang_up(handler: _Handler) -> None:
    import select

    owner = handler.server.owner
    while not owner.closing.is_set():
        if select.select([handler.connection], [], [], 0.05)[0]:
            owner.hung_up.set()
            return


def _chat(text: str, call: tuple[str, str] | None, call_id: str, finish: str):
    def chunk(delta: dict[str, Any], reason: str | None = None) -> dict[str, Any]:
        return {
            "id": "c1", "object": "chat.completion.chunk", "created": 1, "model": "m",
            "choices": [{"index": 0, "delta": delta, "finish_reason": reason}],
        }

    if text:
        yield chunk({"role": "assistant", "content": text})
    yield None
    if call:
        yield chunk({"tool_calls": [{
            "index": 0, "id": call_id, "type": "function", "function": {"name": call[0], "arguments": call[1]},
        }]})
    yield chunk({}, finish or ("tool_calls" if call else "stop"))
    yield "[DONE]"


def _responses(text: str, call: tuple[str, str] | None, call_id: str, finish: str):
    output: list[dict[str, Any]] = []
    base = {
        "id": "r1", "object": "response", "created_at": 1, "model": "m", "parallel_tool_calls": True,
        "tool_choice": "auto", "tools": [], "output": [],
    }
    yield {"type": "response.created", "sequence_number": 0, "response": {**base, "status": "in_progress"}}
    if text:
        yield {
            "type": "response.output_text.delta", "sequence_number": 1, "item_id": "m1", "output_index": 0,
            "content_index": 0, "delta": text, "logprobs": [],
        }
        output.append({
            "type": "message", "id": "m1", "role": "assistant", "status": "completed",
            "content": [{"type": "output_text", "text": text, "annotations": []}],
        })
    yield None
    if call:
        output.append({
            "type": "function_call", "id": "f1", "call_id": call_id, "name": call[0], "arguments": call[1],
            "status": "completed",
        })
    done = {**base, "status": "completed", "output": output}
    kind = "response.completed"
    if finish:
        kind = "response.incomplete"
        done.update(status="incomplete", incomplete_details={"reason": finish})
    yield {"type": kind, "sequence_number": 2, "response": done}


def _messages(text: str, call: tuple[str, str] | None, call_id: str, finish: str):
    yield {"type": "message_start", "message": {
        "id": "a1", "type": "message", "role": "assistant", "model": "m", "content": [], "stop_reason": None,
        "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1},
    }}
    index = 0
    if text:
        yield {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}
        yield {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}}
    yield None
    if text:
        yield {"type": "content_block_stop", "index": 0}
        index = 1
    if call:
        yield {"type": "content_block_start", "index": index, "content_block": {
            "type": "tool_use", "id": call_id, "name": call[0], "input": {},
        }}
        yield {"type": "content_block_delta", "index": index, "delta": {
            "type": "input_json_delta", "partial_json": call[1],
        }}
        yield {"type": "content_block_stop", "index": index}
    yield {
        "type": "message_delta", "delta": {
            "stop_reason": finish or ("tool_use" if call else "end_turn"), "stop_sequence": None,
        }, "usage": {"output_tokens": 2},
    }
    yield {"type": "message_stop"}


__all__ = ["PROTOCOLS", "FakeModelServer", "answer", "drop", "failure", "raw", "silent"]
