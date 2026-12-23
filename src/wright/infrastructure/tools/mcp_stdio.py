"""Run a local MCP server and speak newline-delimited JSON-RPC with it.

The MCP SDK has a stdio transport, but it writes the server's stderr straight
to the terminal, logs a traceback for every stray line on stdout, does not say
how the process ended, and leaves the server's own children running when the
server itself exits politely. This module replaces it. On Windows it uses the
SDK's search for the program, which finds ``npx.cmd`` for ``npx``. It does not
use the SDK's Job Object: that is put around a server that already runs, so
what a launcher starts at once can be outside it and stay behind.
"""

from __future__ import annotations

import json
import os
import signal
import sys
import threading
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

from ...core.lazy_import import lazy_module
from ...core.logger import get_logger

logger = get_logger(__name__)

anyio = lazy_module("anyio")
mcp_types = lazy_module("mcp.types")
mcp_message = lazy_module("mcp.shared.message")
mcp_stdio = lazy_module("mcp.client.stdio")
mcp_windows = lazy_module("mcp.os.win32.utilities")
windows_job = lazy_module("wright.infrastructure.runtime.windows_job")

_EXIT_GRACE = 2.0
_TERM_GRACE = 1.5
_JOB_GRACE = 5.0
# One message longer than this is a runaway server, not an answer.
_MAX_LINE_BYTES = 64 * 1024 * 1024
_TAIL_LINES = 20


class ServerOutput:
    """The last lines a server printed outside the protocol, and how it ended."""

    def __init__(self) -> None:
        self.exit_code: int | None = None
        self.problem = ""
        self._lines: deque[str] = deque(maxlen=_TAIL_LINES)
        self._reader: threading.Thread | None = None

    def add(self, line: bytes | str) -> None:
        text = line.decode("utf-8", "replace") if isinstance(line, bytes) else line
        if text.strip():
            self._lines.append(text.strip()[:500])

    def tail(self, lines: int = 5) -> str:
        """The newest lines, complete once the process has ended."""
        if self._reader is not None and self.exit_code is not None:
            self._reader.join(timeout=0.3)
        return "\n".join(list(self._lines)[-lines:])

    def open_stderr(self) -> int:
        """A descriptor for the server's stderr. It is always drained, so the server never blocks on it."""
        read_end, write_end = os.pipe()

        def drain() -> None:
            pending = b""
            with os.fdopen(read_end, "rb", buffering=0) as stream:
                while chunk := stream.read(65_536):
                    *lines, pending = (pending + chunk).split(b"\n")
                    for line in lines[-_TAIL_LINES:]:
                        self.add(line)
                    pending = pending[-4_096:]
            self.add(pending)

        self._reader = threading.Thread(target=drain, name="mcp-stderr", daemon=True)
        self._reader.start()
        return write_end


def program_in(command: str, cwd: Path | None) -> str:
    """``command`` with a relative path such as ``./server`` made absolute from ``cwd``.

    Windows looks a program up from Wright's own directory, not the one the
    server is given. A bare name is left alone: it is searched in PATH.
    """
    if cwd is None or not any(mark in command for mark in ("/", os.sep)):
        return command
    return str(cwd / command)


@asynccontextmanager
async def stdio_transport(
    command: str, args: list[str], env: dict[str, str] | None, output: ServerOutput, cwd: Path | None = None,
) -> AsyncIterator[tuple[Any, Any]]:
    """Start the server in ``cwd`` (Wright's own directory when None) and yield its ``(read, write)`` streams."""
    stderr = output.open_stderr()
    start, stop = (_start_windows, _stop_windows) if sys.platform == "win32" else (_start_posix, _stop_posix)
    try:
        process = await start(command, args, {**mcp_stdio.get_default_environment(), **(env or {})}, stderr, cwd)
    finally:
        # The server holds its own copy; ours would keep the drain thread waiting.
        os.close(stderr)
    async with _streams(process, output, stop) as streams:
        yield streams


async def _start_posix(command: str, args: list[str], env: dict[str, str], stderr: int, cwd: Path | None) -> Any:
    return await anyio.open_process(
        [program_in(command, cwd), *args], env=env, stderr=stderr, cwd=cwd, start_new_session=True,
    )


async def _start_windows(command: str, args: list[str], env: dict[str, str], stderr: int, cwd: Path | None) -> Any:
    program = mcp_windows.get_windows_executable_command(program_in(command, cwd))
    process = await anyio.open_process(
        [program, *args], env=env, stderr=stderr, cwd=cwd, creationflags=windows_job.CREATE_FLAGS,
    )
    # It waits to be let go, so that nothing it starts can be outside the job.
    try:
        process.job = windows_job.ProcessJob(process.pid)
    except BaseException:  # it has ended the process
        with anyio.CancelScope(shield=True):
            await process.aclose()
        raise
    return process


@asynccontextmanager
async def _streams(
    process: Any, output: ServerOutput, stop: Callable[[Any], Awaitable[None]],
) -> AsyncIterator[tuple[Any, Any]]:
    incoming, read = anyio.create_memory_object_stream(0)
    write, outgoing = anyio.create_memory_object_stream(0)

    async def receive() -> None:
        async with incoming:
            with suppress(anyio.ClosedResourceError, anyio.BrokenResourceError):
                async for line in _lines(process.stdout, output):
                    message = _parse(line)
                    if message is None:
                        output.add(line)
                    else:
                        await incoming.send(message)
            if output.exit_code is None:
                # Closing stdout is usually the first sign of an exit; the code follows.
                with anyio.move_on_after(0.5):
                    output.exit_code = await process.wait()

    async def send() -> None:
        async with outgoing:
            async for message in outgoing:
                data = message.message.model_dump_json(by_alias=True, exclude_none=True)
                try:
                    await process.stdin.send(data.encode("utf-8", "replace") + b"\n")
                except (anyio.ClosedResourceError, anyio.BrokenResourceError, OSError):
                    return  # the reader reports the end

    try:
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(receive)
            tasks.start_soon(send)
            try:
                yield read, write
            finally:
                tasks.cancel_scope.cancel()
    finally:
        with anyio.CancelScope(shield=True):
            with suppress(Exception):
                await process.stdin.aclose()
            with anyio.move_on_after(_EXIT_GRACE):
                await process.wait()
            await stop(process)
            with suppress(Exception):
                await process.aclose()
            for stream in (read, write, incoming, outgoing):
                await stream.aclose()


async def _lines(stdout: Any, output: ServerOutput) -> AsyncIterator[bytes]:
    parts: list[bytes] = []
    size = 0
    async for chunk in stdout:
        if b"\n" not in chunk:
            parts.append(chunk)
            size += len(chunk)
            if size > _MAX_LINE_BYTES:
                output.problem = f"sent a message larger than {_MAX_LINE_BYTES // (1024 * 1024)} MB"
                return
            continue
        *lines, rest = b"".join((*parts, chunk)).split(b"\n")
        parts, size = [rest], len(rest)
        for line in lines:
            if line.strip():
                yield line


def _parse(line: bytes) -> Any:
    """The message on a line, or None for anything that is not one."""
    try:
        return mcp_message.SessionMessage(mcp_types.JSONRPCMessage.model_validate_json(line))
    except ValueError:
        pass
    # Bytes that are not UTF-8 and lone surrogates are damaged text inside a
    # good message: repair the text rather than leave the call unanswered.
    try:
        value = json.loads(line.decode("utf-8", "replace"))
        repaired = json.dumps(value, ensure_ascii=False).encode("utf-8", "replace")
        return mcp_message.SessionMessage(mcp_types.JSONRPCMessage.model_validate_json(repaired))
    except (ValueError, RecursionError):
        return None


async def _stop_windows(process: Any) -> None:
    """End the server and everything it started."""
    if not await process.job.end(_JOB_GRACE, anyio.sleep):
        logger.warning("an MCP server had not ended %g seconds after it was stopped", _JOB_GRACE)
    with anyio.move_on_after(1.0):
        await process.wait()


async def _stop_posix(process: Any) -> None:
    """End the server and everything it started that is still in its group."""
    for sign, grace in ((signal.SIGTERM, _TERM_GRACE), (signal.SIGKILL, 1.0)):
        try:
            # start_new_session made the server's pid the id of its group.
            os.killpg(process.pid, sign)
        except (ProcessLookupError, PermissionError):
            break  # nobody left; macOS says "not permitted" for a group of zombies
        with anyio.move_on_after(grace):
            await process.wait()
            while _group_alive(process.pid):
                await anyio.sleep(0.05)
            break


def _group_alive(group: int) -> bool:
    try:
        os.killpg(group, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


__all__ = ["ServerOutput", "program_in", "stdio_transport"]
