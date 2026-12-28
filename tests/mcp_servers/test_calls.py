"""Calling tools: lost connections, deadlines, stops, odd results and changing tools."""

from __future__ import annotations

import http.server
import logging
import threading
import time
from dataclasses import replace

import pytest

from tests.mcp_servers.helpers import (
    alive,
    call,
    free_port,
    kill_server,
    local,
    pids,
    remote,
    rows,
    running,
    script,
    seen,
    until,
    web_server,
)
from wright.application.agent import prepare_model_tools
from wright.application.tool_execution.validation import validate_tool_arguments
from wright.domain.model.session import Session
from wright.domain.model.tool_runtime import ToolCancelledError, ToolRuntime
from wright.infrastructure.tools.mcp_client import McpManager


def test_a_crash_fails_that_call_and_the_next_one_connects_again(tmp_path):
    log = tmp_path / "log"
    with running(local(env={"MCP_TEST_LOG": str(log)})) as manager:
        started = time.monotonic()
        crashed = call(manager, "s__crash")
        assert not crashed.ok and "exited with code 3" in crashed.err
        # The server may have acted before it died, so the call is not repeated by itself.
        assert "may have taken effect" in crashed.err
        assert until(lambda: rows(manager)["s"]["status"] == "disconnected")
        assert call(manager, "s__echo", {"text": "back"}).data["content"] == "back"
        assert time.monotonic() - started < 8
        assert rows(manager)["s"]["status"] == "connected"
    assert len(pids(log)) == 2 and not any(alive(pid) for pid in pids(log))


@pytest.mark.parametrize("kind", ["http", "sse"])
def test_a_remote_server_that_dies_mid_call_and_returns(kind):
    port = free_port()
    with running_after(kind, port) as (manager, process):
        threading.Timer(0.5, process.kill).start()
        started = time.monotonic()
        lost = call(manager, "s__slow", {"seconds": 40})
        assert not lost.ok and "connection ended" in lost.err
        assert time.monotonic() - started < 15  # not the 40 s of the call, nor its timeout
        down = call(manager, "s__echo", {"text": "x"})
        assert not down.ok and "cannot reach" in down.err
        with web_server(kind, port):
            assert call(manager, "s__echo", {"text": "back"}).data["content"] == "back"


def test_a_restarted_http_server_is_found_again_without_a_failed_call(caplog):
    caplog.set_level(logging.DEBUG, logger="httpcore")  # shown when it fails: which request, on which connection
    port = free_port()
    with running_after("http", port) as (manager, process):
        kill_server(process, port)
        with web_server("http", port):
            again = call(manager, "s__echo", {"text": "same"})
            assert again.ok, again.err
            assert again.data["content"] == "same"


def test_a_closed_connection_is_not_used_again(monkeypatch, caplog):
    """Windows does not say that the other side closed an idle connection; a request sent on it fails."""
    from httpcore._backends.anyio import AnyIOStream

    caplog.set_level(logging.DEBUG, logger="httpcore")
    known = AnyIOStream.get_extra_info
    monkeypatch.setattr(
        AnyIOStream, "get_extra_info", lambda self, info: False if info == "is_readable" else known(self, info),
    )
    port = free_port()
    with running_after("http", port, "--json") as (manager, process):
        kill_server(process, port)
        with web_server("http", port, "--json"):
            again = call(manager, "s__echo", {"text": "same"})
            assert again.ok, again.err
            assert again.data["content"] == "same"


def running_after(kind, port, *faults):
    from contextlib import contextmanager

    @contextmanager
    def both():
        with web_server(kind, port, *faults) as process, running(remote(kind, port)) as manager:
            assert call(manager, "s__echo", {"text": "hi"}).ok
            yield manager, process

    return both()


@pytest.mark.parametrize("kind", ["stdio", "http", "sse"])
def test_a_timeout_cancels_the_call_on_the_server(kind, tmp_path, monkeypatch):
    log = tmp_path / "log"
    monkeypatch.setenv("MCP_TEST_LOG", str(log))
    port = free_port()
    if kind == "stdio":
        with running(local(env={"MCP_TEST_LOG": str(log)}, timeout=0.6)) as manager:
            _times_out(manager, log)
    else:
        with web_server(kind, port), running(remote(kind, port, timeout=0.6)) as manager:
            _times_out(manager, log)


def _times_out(manager, log):
    result = call(manager, "s__slow", {"seconds": 30})
    assert "no answer within 0.6s" in result.err and '"timeout"' in result.err
    assert until(lambda: "cancelled" in seen(log))
    assert call(manager, "s__echo", {"text": "still fine"}).ok


def test_stopping_reaches_the_server_at_once(tmp_path):
    log = tmp_path / "log"
    stop = threading.Event()
    with running(local(env={"MCP_TEST_LOG": str(log)})) as manager:
        threading.Timer(0.5, stop.set).start()
        started = time.monotonic()
        with pytest.raises(ToolCancelledError):
            call(manager, "s__slow", {"seconds": 30}, ToolRuntime(cancellation_check=stop.is_set))
        assert time.monotonic() - started < 2
        assert until(lambda: "cancelled" in seen(log))
        assert "finished" not in seen(log)
        assert call(manager, "s__echo", {"text": "still fine"}).ok


def test_calls_run_side_by_side_and_keep_their_answers():
    with running(local()) as manager:
        answers: dict[int, str] = {}

        def one(number: int) -> None:
            call(manager, "s__slow", {"seconds": 0.5})
            answers[number] = call(manager, "s__echo", {"text": str(number)}).data["content"]

        started = time.monotonic()
        threads = [threading.Thread(target=one, args=(number,)) for number in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert answers == {number: str(number) for number in range(8)}
        assert time.monotonic() - started < 3


def test_large_binary_and_failed_results(tmp_path):
    with running(local()) as manager:
        big = call(manager, "s__big")
        assert big.ok and len(str(big.to_model_dict())) < 100_000
        assert "of 3000000 characters left out" in big.data["content"]
        blob = call(manager, "s__blob")
        assert blob.ok and len(str(blob.to_model_dict())) < 1_000
        assert "application/octet-stream" in blob.data["content"]
        failed = call(manager, "s__fail")
        assert (failed.ok, failed.err) == (False, "the disk is full")
        assert "bad thing" in call(manager, "s__raise").err


ODD = """
import json, sys
tools = [{"name": "odd", "inputSchema": {"type": "object"}}, {"name": "null", "inputSchema": None}, {"description": "no name"}]
for line in sys.stdin.buffer:
    ask = json.loads(line)
    if "id" not in ask: continue
    out = {"initialize": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "o", "version": "1"}},
           "tools/list": {"tools": tools}}.get(ask["method"])
    if out is None:
        kind = ask["params"]["arguments"].get("kind")
        out = {"content": "not a list"} if kind == "shape" else {"content": [{"type": "text", "text": "@@"}]}
    text = json.dumps({"jsonrpc": "2.0", "id": ask["id"], "result": out}).encode()
    if b"@@" in text:
        text = text.replace(b"@@", b"\\xff\\xfe ok" if kind == "bytes" else b"\\\\ud800 ok")
    sys.stdout.buffer.write(text + b"\\n"); sys.stdout.buffer.flush()
"""


def test_answers_that_break_the_rules():
    with running(script(ODD), call_timeout=3) as manager:
        # One entry without a name does not cost the server its other tools.
        assert rows(manager)["s"]["tools"] == ["mcp__s__odd", "mcp__s__null"]
        assert "was skipped" in rows(manager)["s"]["notes"][0]
        assert "does not follow the protocol" in call(manager, "s__odd", {"kind": "shape"}).err
        for kind in ("bytes", "surrogate"):
            result = call(manager, "s__odd", {"kind": kind})
            assert result.ok and result.data["content"].endswith(" ok")
            str(result.to_dict()).encode("utf-8")


def test_a_changed_tool_list_is_there_for_the_next_request():
    with running(local()) as manager:
        assert manager.changed_tools() is None
        call(manager, "s__grow")
        assert "mcp__s__grown" in {tool.name for tool in manager.changed_tools()}
        assert call(manager, "s__grown").ok
        call(manager, "s__shrink")
        assert "mcp__s__echo" not in {tool.name for tool in manager.changed_tools()}


def test_every_page_of_tools_is_read():
    with running(local("s", "--pages")) as manager:
        assert len(manager.tools()) == 12


def _offered(manager, tmp_path):
    tools = [replace(tool, defer_to_model=True) for tool in manager.tools()]
    return prepare_model_tools(Session.create("x", tmp_path), tools)


def test_repeated_names_and_names_the_model_api_refuses(tmp_path):
    names = "same,same,a b,x/y,中文," + "n" * 100
    with running(local("s", "--tools", names)) as manager:
        prepared = _offered(manager, tmp_path)
        assert [tool.name for tool in prepared.tools][:3] == ["mcp__s__same", "mcp__s__a b", "mcp__s__x/y"]
        assert "more than once" in rows(manager)["s"]["notes"][0]
        assert all(len(name) <= 64 and name.isascii() for name in prepared.names)
        assert call(manager, "s__中文").data["content"] == "ran 中文"


def test_servers_whose_names_run_into_each_other(tmp_path):
    with running(local("a", "--tools", "b__c,x"), local("a__b", "--tools", "c,y")) as manager:
        assert [tool.name for tool in _offered(manager, tmp_path).tools][:3] == ["mcp__a__b__c", "mcp__a__x", "mcp__a__b__y"]


def test_broken_and_remote_schemas_stay_usable_without_a_network_request():
    asked: list[str] = []

    class Schemas(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *_args):
            return

    schemas = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Schemas)
    threading.Thread(target=schemas.serve_forever, daemon=True).start()
    try:
        with running(local("s", "--bad-schema", f"http://127.0.0.1:{schemas.server_port}/x.json")) as manager:
            tools = {tool.name: tool for tool in manager.tools()}
            for name in ("bad_schema", "remote_ref"):
                tool = tools[f"mcp__s__{name}"]
                assert validate_tool_arguments(tool, {"x": 1}) is None
                assert "x-original-schema" in tool.parameters  # the model still sees what the server said
                assert call(manager, f"s__{name}", {"x": 1}).ok
            # Any other tool with such a schema is refused, not looked up.
            direct = replace(tool, parameters=tool.parameters["x-original-schema"])
            assert not validate_tool_arguments(direct, {"x": 1}).ok
    finally:
        schemas.shutdown()
        schemas.server_close()
    assert asked == []


def test_closing_ends_every_process_and_leaves_other_sessions_alone(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    with running(local("s", "--child", env={"MCP_TEST_LOG": str(second)})) as other:
        with running(local("s", "--child", env={"MCP_TEST_LOG": str(first)})):
            assert len(pids(first)) == 2 and all(alive(pid) for pid in pids(first))
        # The child outlives a server that exits politely, unless its group is ended.
        assert until(lambda: not any(alive(pid) for pid in pids(first)), 3)
        assert call(other, "s__echo", {"text": "hi"}).ok
        assert all(alive(pid) for pid in pids(second))
    assert until(lambda: not any(alive(pid) for pid in pids(second)), 3)


def test_closing_during_a_call_and_while_connecting_does_not_wait_for_them(tmp_path):
    log = tmp_path / "log"
    manager = McpManager([local(env={"MCP_TEST_LOG": str(log)}), local("late", "--delay", "30", env={"MCP_TEST_LOG": str(log)})])
    manager.start(wait=2)
    # A busy machine may need longer than that to start the first server.
    assert until(lambda: "mcp__s__slow" in {tool.name for tool in manager.tools()}, 30)
    results: list = []
    thread = threading.Thread(target=lambda: results.append(call(manager, "s__slow", {"seconds": 30})))
    thread.start()
    assert until(lambda: any(line.startswith("started") for line in seen(log)))
    started = time.monotonic()
    manager.shutdown()
    thread.join(timeout=5)
    assert time.monotonic() - started < 9
    assert results and not results[0].ok
    assert [pid for pid in pids(log) if alive(pid)] == []
    manager.shutdown()  # again, harmless


def test_connecting_again_by_hand(tmp_path):
    flag = tmp_path / "ready"
    code = (
        f"import os, runpy, sys\nif not os.path.exists({str(flag)!r}): sys.exit('not ready')\n"
        f"sys.argv = ['server.py']\nrunpy.run_path({local().args[0]!r}, run_name='__main__')"
    )
    with running(script(code)) as manager:
        assert rows(manager)["s"]["status"] == "failed"
        flag.touch()
        manager.reconnect("s")
        assert rows(manager)["s"]["status"] == "connected"
        assert "mcp__s__echo" in {tool.name for tool in manager.changed_tools()}
        before = call(manager, "s__pid").data["content"]
        manager.reconnect("s")
        assert call(manager, "s__pid").data["content"] != before
