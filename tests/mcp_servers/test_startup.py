"""Connecting: one bad server never blocks or breaks the others, and says what is wrong."""

from __future__ import annotations

import time
from types import SimpleNamespace

import anyio
import pytest

from tests.mcp_servers.helpers import (
    SLOWER,
    alive,
    call,
    free_port,
    local,
    pids,
    remote,
    rows,
    running,
    script,
    until,
    web_server,
)
from wright.infrastructure.tools import mcp_stdio
from wright.infrastructure.tools.mcp_client import McpServerConfig

HANDSHAKE = (
    "import sys\nfor line in sys.stdin:\n"
    " print('{\"jsonrpc\":\"2.0\",\"id\":0,\"result\":{\"protocolVersion\":\"1999\",\"capabilities\":{},"
    "\"serverInfo\":{\"name\":\"a\",\"version\":\"1\"}}}', flush=True)"
)


@pytest.mark.parametrize(("bad", "reason", "words"), [
    (McpServerConfig("bad", command="no-such-program"), "command_not_found", "command not found: no-such-program"),
    (McpServerConfig("bad", command="npx -y thing"), "command_not_found", "put the arguments in args"),
    (script("import sys; print('set MY_VAR first', file=sys.stderr); sys.exit(3)", "bad"), "exited", "set MY_VAR first"),
    (script("print('usage: tool FILE')", "bad"), "exited", "usage: tool FILE"),
    (script(HANDSHAKE, "bad"), "protocol", "Unsupported protocol version"),
    (remote("http", 9, "bad"), "unreachable", "cannot reach http://127.0.0.1:9/mcp"),
    (remote("sse", 9, "bad"), "unreachable", "cannot reach http://127.0.0.1:9/sse"),
], ids=["missing", "arguments in command", "exits", "not a server", "handshake", "http down", "sse down"])
def test_a_server_that_cannot_start_is_explained_and_the_others_work(bad, reason, words):
    with running(bad, local("good")) as manager:
        state = rows(manager)
        assert (state["bad"]["status"], state["bad"]["reason"]) == ("failed", reason)
        assert words in state["bad"]["error"]
        assert state["good"]["status"] == "connected"
        assert call(manager, "good__echo", {"text": "hi"}).data["content"] == "hi"


def test_the_exit_code_is_named():
    with running(script("raise SystemExit(7)")) as manager:
        assert "exited with code 7" in rows(manager)["s"]["error"]


def test_the_windows_way_of_starting_reports_the_same(monkeypatch, tmp_path):
    """The SDK's Windows helpers run anywhere, without the Job Object; the rest is shared code."""
    monkeypatch.setattr(mcp_stdio, "_start_posix", mcp_stdio._start_windows)
    monkeypatch.setattr(mcp_stdio, "_stop_posix", mcp_stdio._stop_windows)
    log = tmp_path / "log"
    with running(script("raise SystemExit(7)", "bad"), local("good", env={"MCP_TEST_LOG": str(log)})) as manager:
        assert "exited with code 7" in rows(manager)["bad"]["error"]
        assert call(manager, "good__echo", {"text": "hi"}).data["content"] == "hi"
    assert pids(log) and not any(alive(pid) for pid in pids(log))


def test_a_slow_server_does_not_hold_the_session_and_its_tools_arrive_later():
    with running(local("slow", "--delay", str(2 * SLOWER)), local("good"), wait=0.8 * SLOWER) as manager:
        assert rows(manager)["slow"]["status"] == "connecting"
        names = {tool.name for tool in manager.tools()}
        assert "mcp__good__echo" in names and "mcp__slow__echo" not in names
        assert manager.changed_tools() is None
        assert until(lambda: rows(manager)["slow"]["status"] == "connected", 10 * SLOWER)
        assert "mcp__slow__echo" in {tool.name for tool in manager.changed_tools()}
        assert manager.changed_tools() is None
        assert call(manager, "slow__echo", {"text": "late"}).ok


def test_a_server_that_never_answers_is_given_up_and_its_process_is_ended(tmp_path):
    log = tmp_path / "log"
    stuck = local("stuck", "--stubborn", "--child", env={"MCP_TEST_LOG": str(log)}, startup_timeout=1.5)
    with running(stuck, local("good")) as manager:
        assert rows(manager)["stuck"]["reason"] == "timeout"
        assert "no answer within 1.5s" in rows(manager)["stuck"]["error"]
        assert rows(manager)["good"]["status"] == "connected"
        assert len(pids(log)) == 2
        # It ignores SIGTERM, so this needs the forced end.
        assert until(lambda: not any(alive(pid) for pid in pids(log)))


def test_servers_connect_side_by_side():
    started = time.monotonic()
    with running(*(local(name, "--delay", str(1.5 * SLOWER)) for name in "abc")) as manager:
        assert {row["status"] for row in manager.servers()} == {"connected"}
        assert time.monotonic() - started < 4 * SLOWER  # one after the other takes more than 4.5


def test_noise_on_stdout_and_a_flood_on_stderr_stay_off_the_terminal(capfd):
    with running(local("noisy", "--noise", "--stderr", "2000")) as manager:
        assert rows(manager)["noisy"]["status"] == "connected"
        assert call(manager, "noisy__echo", {"text": "hi"}).ok
    shown = capfd.readouterr()
    assert "Starting server" not in shown.out + shown.err
    assert "eeee" not in shown.err and "Traceback" not in shown.err


def test_a_refused_token_asks_for_sign_in_and_is_not_shown():
    port = free_port()
    with web_server("http", port, "--require-token", "right"):
        wrong = remote("http", port, headers={"Authorization": "Bearer wrong-token-value"})
        with running(wrong) as manager:
            assert rows(manager)["s"]["status"] == "auth_required"
            assert "wrong-token-value" not in str(manager.servers())
        with running(remote("http", port, headers={"Authorization": "Bearer right"})) as manager:
            assert call(manager, "s__echo", {"text": "hi"}).ok


def test_a_page_that_is_not_mcp_fails_at_once_instead_of_timing_out():
    port = free_port()
    with web_server("http", port):
        wrong = McpServerConfig("s", transport="http", url=f"http://127.0.0.1:{port}/nothing")
        started = time.monotonic()
        with running(wrong) as manager:
            assert "HTTP 404" in rows(manager)["s"]["error"]
        assert time.monotonic() - started < 5


def test_credentials_stay_out_of_errors_output_and_logs(capfd, tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    code = "import os, sys; print('bad key', os.environ['SERVICE_TOKEN'], sys.argv[-1], file=sys.stderr); sys.exit(1)"
    broken = script(code, "broken", env={"SERVICE_TOKEN": "env-secret-value"})
    broken.args += ["--api-key", "arg-secret-value"]
    down = McpServerConfig("down", transport="http", url="http://127.0.0.1:9/mcp?api_key=url-secret-value")
    with running(broken, down, local("talks", env={"FIXTURE_TOKEN": "tool-secret-value"})) as manager:
        answer = call(manager, "talks__secret")
        assert "rejected key [redacted]" in answer.err
        everything = str(manager.servers()) + str(answer.to_dict()) + repr(manager.configs)
        assert "bad key" in everything
    shown = capfd.readouterr()
    everything += shown.out + shown.err
    everything += "".join(path.read_text(encoding="utf-8") for path in (tmp_path / "home").rglob("*.log"))
    assert "secret-value" not in everything


def test_ending_a_windows_server_waits_for_all_it_started(monkeypatch):
    steps = []
    left = [2, 1, 0]
    jobs = SimpleNamespace(
        JobObjectBasicAccountingInformation=1,
        TerminateJobObject=lambda job, code: steps.append("end"),
        QueryInformationJobObject=lambda job, kind: steps.append(left[0]) or {"ActiveProcesses": left.pop(0)},
    )

    async def close(process):
        steps.append("close")

    async def wait():
        steps.append("exited")

    monkeypatch.setattr(mcp_stdio, "mcp_windows", SimpleNamespace(win32job=jobs, terminate_windows_process_tree=close))
    anyio.run(mcp_stdio._stop_windows, SimpleNamespace(_job_object=7, wait=wait))
    assert steps == ["end", 2, 1, 0, "close", "exited"]
