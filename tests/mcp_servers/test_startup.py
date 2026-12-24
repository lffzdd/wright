"""Connecting: one bad server never blocks or breaks the others, and says what is wrong."""

from __future__ import annotations

import os
import signal
import sys
import time
from contextlib import suppress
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


@pytest.mark.skipif(sys.platform == "win32", reason="the real one is used there")
def test_the_windows_way_of_starting_reports_the_same(monkeypatch, tmp_path):
    """Everything but the Job Object itself runs anywhere."""
    class Job:
        def __init__(self, pid):
            self.pid = pid

        async def end(self, seconds, sleep):
            with suppress(ProcessLookupError):
                os.kill(self.pid, signal.SIGTERM)
            return True

    monkeypatch.setattr(mcp_stdio, "windows_job", SimpleNamespace(CREATE_FLAGS=0, ProcessJob=Job))
    monkeypatch.setattr(mcp_stdio, "_start_posix", mcp_stdio._start_windows)
    monkeypatch.setattr(mcp_stdio, "_stop_posix", mcp_stdio._stop_windows)
    log = tmp_path / "log"
    with running(script("raise SystemExit(7)", "bad"), local("good", env={"MCP_TEST_LOG": str(log)})) as manager:
        assert "exited with code 7" in rows(manager)["bad"]["error"]
        assert call(manager, "good__echo", {"text": "hi"}).data["content"] == "hi"
    assert pids(log) and not any(alive(pid) for pid in pids(log))


def test_a_slow_server_does_not_hold_the_session_and_its_tools_arrive_later():
    with running(local("slow", "--delay", str(4 * SLOWER)), local("good"), wait=0.8 * SLOWER) as manager:
        assert rows(manager)["slow"]["status"] == "connecting"
        assert until(lambda: rows(manager)["good"]["status"] == "connected", 3 * SLOWER)  # a busy computer needs longer
        names = {tool.name for tool in manager.tools()}
        assert "mcp__good__echo" in names and "mcp__slow__echo" not in names
        manager.changed_tools()
        assert manager.changed_tools() is None
        assert until(lambda: rows(manager)["slow"]["status"] == "connected", 20 * SLOWER)
        assert "mcp__slow__echo" in {tool.name for tool in manager.changed_tools()}
        assert manager.changed_tools() is None
        assert call(manager, "slow__echo", {"text": "late"}).ok


def test_a_server_that_never_answers_is_given_up_and_its_process_is_ended(tmp_path):
    log = tmp_path / "log"
    limit = 1.5 * SLOWER  # long enough for both processes to write their pid
    stuck = local("stuck", "--stubborn", "--child", env={"MCP_TEST_LOG": str(log)}, startup_timeout=limit)
    with running(stuck, local("good")) as manager:
        assert rows(manager)["stuck"]["reason"] == "timeout"
        assert f"no answer within {limit:g}s" in rows(manager)["stuck"]["error"]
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


@pytest.mark.skipif(sys.platform != "win32", reason="Job Objects")
def test_nothing_a_windows_launcher_starts_is_outside_the_job(tmp_path):
    """A venv's python.exe starts the real one at once. Neither may be missed, or still be there after the end."""
    from wright.infrastructure.runtime.windows_job import CREATE_FLAGS, ProcessJob

    async def once(log):
        code = (
            "import os, subprocess, sys, time\n"
            "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'])\n"
            f"open({str(log)!r}, 'a').write(f'pid {{os.getpid()}}\\npid {{child.pid}}\\n')\n"
            "time.sleep(600)"
        )
        process = await anyio.open_process([sys.executable, "-c", code], creationflags=CREATE_FLAGS)
        job = ProcessJob(process.pid)
        with anyio.fail_after(60):
            while len(pids(log)) < 2:
                await anyio.sleep(0.02)
        started = {process.pid, *pids(log)}
        assert started <= set(job.members())
        members = job.members()
        assert await job.end(10, anyio.sleep)
        assert [pid for pid in members if alive(pid)] == []
        await process.aclose()

    async def several():
        async with anyio.create_task_group() as tasks:
            for number in range(8):
                tasks.start_soon(once, tmp_path / f"log{number}")

    anyio.run(several)
