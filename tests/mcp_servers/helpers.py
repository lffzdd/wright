"""Start real MCP servers for tests; see ``server.py`` for their faults."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from wright.domain.model.tool_runtime import ToolRuntime
from wright.infrastructure.tools.mcp_client import McpManager, McpServerConfig

SERVER = Path(__file__).with_name("server.py")
# Starting Python with the SDK takes a few seconds on the Windows machines of the CI.
SLOWER = 4 if sys.platform == "win32" else 1


def local(name: str = "s", *faults: str, **options) -> McpServerConfig:
    return McpServerConfig(name, command=sys.executable, args=[str(SERVER), *faults], **options)


def script(code: str, name: str = "s", **options) -> McpServerConfig:
    """A program that is not a real server."""
    return McpServerConfig(name, command=sys.executable, args=["-c", code], **options)


@contextmanager
def running(*configs: McpServerConfig, wait: float | None = None, **options):
    manager = McpManager(list(configs), **options)
    try:
        manager.start(wait)
        yield manager
    finally:
        manager.shutdown()


def call(manager: McpManager, tool: str, arguments: dict | None = None, runtime: ToolRuntime | None = None):
    found = {item.name: item for item in manager.tools()}[f"mcp__{tool}"]
    return found.call(arguments or {}, runtime or ToolRuntime())


def rows(manager: McpManager) -> dict[str, dict]:
    return {row["name"]: row for row in manager.servers()}


def until(met, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if met():
            return True
        time.sleep(0.02)
    return False


def seen(log: Path) -> list[str]:
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def pids(log: Path) -> list[int]:
    return [int(line.split()[1]) for line in seen(log) if line.startswith("pid ")]


def alive(pid: int) -> bool:
    if sys.platform == "win32":  # where os.kill sends console events instead of asking
        import ctypes

        kernel = ctypes.WinDLL("kernel32")
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return False
        try:
            return kernel.WaitForSingleObject(ctypes.c_void_p(handle), 0) == 0x102  # WAIT_TIMEOUT
        finally:
            kernel.CloseHandle(ctypes.c_void_p(handle))
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


@contextmanager
def web_server(kind: str, port: int, *faults: str):
    """An HTTP or SSE server in its own process; yields the process so a test can kill it."""
    process = subprocess.Popen([sys.executable, str(SERVER), f"--{kind}", str(port), *faults])
    try:
        assert until(lambda: listening(port), 15), "the test server did not start"
        yield process
    finally:
        process.kill()
        process.wait()


def listening(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(0.2)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def kill_server(process, port: int) -> None:
    """Return once the port is closed. In a Windows venv ``process`` is a launcher that ends before the server does."""
    process.kill()
    process.wait()
    assert until(lambda: not listening(port), 15), "the killed server still answers"


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def remote(kind: str, port: int, name: str = "s", **options) -> McpServerConfig:
    path = "mcp" if kind == "http" else "sse"
    return McpServerConfig(name, transport=kind, url=f"http://127.0.0.1:{port}/{path}", **options)
