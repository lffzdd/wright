"""One MCP server: connect, serve calls, notice when it goes away, connect again.

Everything here runs on the manager's event loop. The SDK's transports and
sessions are anyio context managers that must be left by the task that entered
them, so each connection lives in one task (``_attempt``) from start to end and
``run`` only supervises it. A call never waits on the SDK alone: it also watches
for the connection's end, its own deadline and the user's stop, because the SDK
leaves a request hanging when an HTTP server dies half way through an answer.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager, suppress
from dataclasses import dataclass, replace
from typing import Any

from ...core.lazy_import import lazy_module
from ...core.logger import get_logger
from ...domain.model.mcp import mask_mcp_url, redact
from ...domain.policy.memory.secrets import mask_secrets
from .mcp_stdio import ServerOutput

logger = get_logger(__name__)

anyio = lazy_module("anyio")
mcp_types = lazy_module("mcp.types")

_TEARDOWN = 5.0
_REFRESH_TIMEOUT = 15.0
_PING_EVERY = 5.0
_MAX_TOOLS = 1_000
_MAX_ERROR_CHARS = 700


class McpServerError(Exception):
    """A call that failed, with the reason as a short code (see ``describe_failure``)."""

    def __init__(self, reason: str, text: str) -> None:
        super().__init__(text)
        self.reason = reason


class McpCallCancelled(Exception):
    """The user stopped the call; the server has been told."""


class _NotDelivered(Exception):
    """The request never reached the server, so sending it again is safe."""


class _Raw:
    """Hands back a result as it came, so one bad field does not hide the rest."""

    @staticmethod
    def model_validate(value: Any) -> Any:
        return value


@dataclass(frozen=True)
class Snapshot:
    """What other threads may read. Replaced as a whole, never changed."""

    status: str = "connecting"  # connecting, connected, disconnected, failed, auth_required
    reason: str = ""
    error: str = ""
    listing: tuple[Any, ...] = ()
    notes: tuple[str, ...] = ()
    prompts: tuple[Any, ...] = ()
    has_resources: bool = False


async def list_all_tools(session: Any) -> tuple[list[Any], list[str]]:
    """Every page of ``tools/list``. An entry that is not a tool is skipped and named, the rest is kept."""
    tools: list[Any] = []
    notes: list[str] = []
    cursor: str | None = None
    seen: set[str] = set()
    while True:
        params = mcp_types.PaginatedRequestParams(cursor=cursor) if cursor else None
        page = await session.send_request(
            mcp_types.ClientRequest(mcp_types.ListToolsRequest(params=params)), _Raw,
        )
        entries = page.get("tools") if isinstance(page, dict) else None
        if not isinstance(entries, list):
            raise McpServerError("protocol", "tools/list did not return a list of tools")
        for entry in entries:
            name = entry.get("name") if isinstance(entry, dict) else None
            if isinstance(entry, dict) and entry.get("inputSchema") is None:
                entry = {**entry, "inputSchema": {"type": "object"}}
            try:
                tool = mcp_types.Tool.model_validate(entry)
            except ValueError as exc:
                notes.append(f"tool {str(name)[:80]!r} was skipped: {_first_line(exc)}")
                continue
            if not tool.name.strip() or any(tool.name == other.name for other in tools):
                notes.append(f"tool {tool.name[:80]!r} was skipped: the server lists that name more than once or empty")
                continue
            tools.append(tool)
        cursor = page.get("nextCursor")
        if not cursor or cursor in seen:
            return tools, notes
        if len(tools) >= _MAX_TOOLS:
            notes.append(f"only the first {len(tools)} tools were loaded")
            return tools, notes
        seen.add(cursor)


@dataclass(frozen=True)
class Offers:
    """What a server has for us, as far as it said so when it connected."""

    tools: tuple[Any, ...] = ()
    notes: tuple[str, ...] = ()
    prompts: tuple[Any, ...] = ()
    has_resources: bool = False


async def list_offers(session: Any) -> Offers:
    known = session.get_server_capabilities()
    others = known is not None and (known.prompts or known.resources)
    try:
        tools, notes = await list_all_tools(session)
    except Exception as exc:
        # A server of prompts or resources alone need not know ``tools/list``.
        if not others or known.tools is not None or getattr(getattr(exc, "error", None), "code", None) != mcp_types.METHOD_NOT_FOUND:
            raise
        tools, notes = [], []
    prompts: list[Any] = []
    if known is not None and known.prompts is not None:
        try:
            prompts = await _list_prompts(session)
        except Exception as exc:
            notes.append(f"its prompts could not be listed: {_first_line(exc)}")
    return Offers(tuple(tools), tuple(notes), tuple(prompts), known is not None and known.resources is not None)


async def _list_prompts(session: Any) -> list[Any]:
    prompts: dict[str, Any] = {}
    cursor: str | None = None
    seen: set[str] = set()
    while len(prompts) < _MAX_TOOLS:
        params = mcp_types.PaginatedRequestParams(cursor=cursor) if cursor else None
        page = await session.send_request(mcp_types.ClientRequest(mcp_types.ListPromptsRequest(params=params)), _Raw)
        for entry in (page.get("prompts") if isinstance(page, dict) else None) or ():
            with suppress(ValueError):
                prompt = mcp_types.Prompt.model_validate(entry)
                prompts.setdefault(prompt.name, prompt)
        cursor = page.get("nextCursor") if isinstance(page, dict) else None
        if not cursor or cursor in seen:
            break
        seen.add(cursor)
    return list(prompts.values())


@asynccontextmanager
async def watched(source: Any, on_end: Callable[[], None], on_error: Callable[[Exception], None]) -> AsyncIterator[Any]:
    """Pass messages on, and report the end of the stream and what was not a message."""
    sender, receiver = anyio.create_memory_object_stream(0)

    async def pump() -> None:
        try:
            async with sender:
                async for message in source:
                    if isinstance(message, Exception):
                        on_error(message)
                    else:
                        await sender.send(message)
        except (anyio.ClosedResourceError, anyio.BrokenResourceError):
            pass
        finally:
            on_end()

    async with anyio.create_task_group() as tasks:
        tasks.start_soon(pump)
        try:
            yield receiver
        finally:
            tasks.cancel_scope.cancel()


Connector = Callable[..., Awaitable[Any]]


class McpConnection:
    def __init__(
        self, cfg: Any, connect: Connector, *, startup_timeout: float, on_change: Callable[[], None],
    ) -> None:
        self.cfg = cfg
        self.startup_timeout = cfg.startup_timeout or startup_timeout
        self.snapshot = Snapshot()
        # Read by other threads: the list is being read again after list_changed.
        self.refreshing = False
        self.settled = threading.Event()
        self._connect = connect
        self._on_change = on_change
        self._kick = asyncio.Event()
        self._closing = False
        self._wanted = False
        self._restart = False
        self._connecting = True
        self._changes = 0
        self._in_flight = 0
        self._session: Any = None
        self._stop = asyncio.Event()
        self._down: asyncio.Future | None = None
        self._idle: asyncio.Future | None = None
        self._fatal: Exception | None = None
        self._background: set[asyncio.Task] = set()

    # ---- supervisor -------------------------------------------------------

    async def run(self) -> None:
        while not self._closing:
            self._wanted = self._restart = False
            self._connecting = True
            self.settled.clear()
            self._publish("connecting")
            await self._one_connection()
            self._notify()
            await self._until(lambda: self._closing or self._wanted)

    async def _one_connection(self) -> None:
        loop = asyncio.get_running_loop()
        output = ServerOutput()
        self._stop, self._fatal = asyncio.Event(), None
        self._down = loop.create_future()
        ready = loop.create_future()
        attempt = asyncio.create_task(self._attempt(ready, output), name=f"mcp:{self.cfg.name}")
        attempt.add_done_callback(lambda _task: self._notify())
        answered = await self._until(
            lambda: ready.done() or attempt.done() or self._closing or self._fatal is not None, self.startup_timeout,
        )
        was_ready = ready.done()
        if was_ready:
            self._session, listed = ready.result()
            self._publish("connected", listed=listed)
            logger.info("MCP server %r connected with %d tools", self.cfg.name, len(listed.tools))
            await self._serve(attempt)
        timed_out = not answered and not attempt.done()
        self._session = None
        if timed_out:
            # Say so now: ending a stuck process takes a few seconds more.
            self._publish("failed", "timeout", self._text(f"no answer within {self.startup_timeout:g}s", output))
        await self._end(attempt, polite=was_ready)
        error = attempt.exception() if attempt.done() and not attempt.cancelled() else None
        if not timed_out and not self._closing and not self._restart:
            reason, text = self._describe(self._fatal or error, output, lost=was_ready)
            status = "auth_required" if reason == "auth_required" else "disconnected" if was_ready else "failed"
            self._publish(status, reason, text)
            log = logger.info if was_ready else logger.warning
            log("MCP server %r %s: %s", self.cfg.name, "disconnected" if was_ready else "did not start", self.snapshot.error)
        elif timed_out:
            logger.warning("MCP server %r did not start: %s", self.cfg.name, self.snapshot.error)
        self._down.set_result(self._fatal or error)

    async def _serve(self, attempt: asyncio.Task) -> None:
        def over() -> bool:
            return attempt.done() or self._stop.is_set() or self._closing or self._restart

        while True:
            await self._until(lambda: over() or self.refreshing)
            if over():
                self.refreshing = False
                return
            await self._read_tools_again(over)

    async def _read_tools_again(self, over: Callable[[], bool]) -> None:
        asked = self._changes
        listing = asyncio.create_task(list_offers(self._session))
        listing.add_done_callback(lambda _task: self._notify())
        await self._until(lambda: listing.done() or over(), _REFRESH_TIMEOUT)
        # A change announced meanwhile needs another look; otherwise waiters may go on.
        again = self._changes != asked
        if listing.done() and listing.exception() is None:
            self._publish("connected", listed=listing.result(), refreshing=again)
            logger.info("MCP server %r now offers %d tools", self.cfg.name, len(self.snapshot.listing))
            return
        listing.cancel()
        await asyncio.wait({listing})
        logger.info("MCP server %r said its tools changed but did not list them", self.cfg.name)
        self.refreshing = again
        self._on_change()

    async def _attempt(self, ready: asyncio.Future, output: ServerOutput) -> None:
        async with AsyncExitStack() as stack:
            session = await self._connect(
                stack, self.cfg, output=output, on_end=self._ended, on_error=self._broken, on_message=self._message,
            )
            listed = await list_offers(session)
            ready.set_result((session, listed))
            self._notify()
            await self._stop.wait()

    async def _end(self, attempt: asyncio.Task, *, polite: bool) -> None:
        self._stop.set()
        if not polite:
            attempt.cancel()
        done, _ = await asyncio.wait({attempt}, timeout=_TEARDOWN)
        if not done:
            attempt.cancel()
            await asyncio.wait({attempt}, timeout=_TEARDOWN)

    def _ended(self) -> None:
        self._stop.set()
        self._notify()

    def _broken(self, error: Exception) -> None:
        """An HTTP answer that is not MCP: the request it belongs to will never be answered."""
        self._fatal = error
        self._ended()

    async def _message(self, message: Any) -> None:
        if isinstance(getattr(message, "root", None), (mcp_types.ToolListChangedNotification, mcp_types.PromptListChangedNotification)):
            self._changes += 1
            self.refreshing = True
            self._notify()

    def _notify(self) -> None:
        self._kick.set()

    async def _until(self, met: Callable[[], bool], timeout: float | None = None) -> bool:
        loop = asyncio.get_running_loop()
        deadline = None if timeout is None else loop.time() + timeout
        while not met():
            self._kick.clear()
            left = None if deadline is None else deadline - loop.time()
            if left is not None and left <= 0:
                return False
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._kick.wait(), left)
        return True

    def _publish(self, status: str, reason: str = "", error: str = "", *, listed: Offers | None = None, refreshing: bool = False) -> None:
        if listed is None:
            self.snapshot = replace(self.snapshot, status=status, reason=reason, error=error)
        else:
            notes = tuple(self._safe(note) for note in listed.notes)
            for note in notes:
                logger.info("MCP server %r: %s", self.cfg.name, note)
            self.snapshot = Snapshot(status, reason, error, listed.tools, notes, listed.prompts, listed.has_resources)
        # After the snapshot: another thread that sees the flag drop reads the new list.
        self.refreshing = refreshing
        if status != "connecting":
            self._connecting = False
            self.settled.set()
        self._notify()
        self._on_change()

    # ---- control, called on the loop ---------------------------------------

    def reconnect(self) -> None:
        if self._connecting:
            return
        self.settled.clear()
        self._restart = self._session is not None
        self._wanted = True
        self._notify()

    def close(self) -> None:
        self._closing = True
        self._notify()

    # ---- calls ---------------------------------------------------------------

    async def call(self, wanted: Any, timeout: float, cancelled: asyncio.Event) -> Any:
        """The raw result of a request such as ``tools/call``. Raises McpServerError or McpCallCancelled."""
        stop = asyncio.create_task(cancelled.wait())
        try:
            for last in (False, True):
                await self._connected(stop)
                try:
                    return await self._send(wanted, timeout, stop)
                except _NotDelivered:
                    if last:
                        raise McpServerError(
                            self.snapshot.reason or "lost", f"could not reach the server: {self.snapshot.error or 'connection closed'}",
                        ) from None
        finally:
            stop.cancel()

    async def _connected(self, stop: asyncio.Task) -> None:
        """Wait for a connection, asking for a new one when it was lost."""
        if self._session is not None and not self._stop.is_set():
            return
        if self._closing:
            raise McpServerError("closed", "the session is closing")
        if not self._connecting:
            self.settled.clear()
            self._wanted = True
            self._notify()
        while not (self._session is not None and not self._stop.is_set()):
            if stop.done():
                raise McpCallCancelled
            if self._closing or (self.settled.is_set() and self._session is None and not self._wanted):
                raise McpServerError(
                    self.snapshot.reason or "lost", f"the server is not connected: {self.snapshot.error or 'the session is closing'}",
                )
            await asyncio.wait({stop}, timeout=0.05)

    async def _send(self, wanted: Any, timeout: float, stop: asyncio.Task) -> Any:
        session, down = self._session, self._down
        assert down is not None
        ident: list[Any] = []

        async def request() -> Any:
            # The SDK numbers a request before its first await, so this is its id.
            ident.append(getattr(session, "_request_id", None))
            return await session.send_request(mcp_types.ClientRequest(wanted), _Raw)

        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        # Only when nothing else was sent meanwhile does a refused connection
        # prove that this very request was the one that did not get through.
        alone = self._in_flight == 0 and not self._background
        self._in_flight += 1
        sending = asyncio.create_task(request())
        try:
            while True:
                left = deadline - loop.time()
                pause = min(left, _PING_EVERY) if self.cfg.transport != "stdio" else left
                await asyncio.wait({sending, down, stop}, timeout=max(0.0, pause), return_when=asyncio.FIRST_COMPLETED)
                if sending.done():
                    return await self._answer(sending, down, alone and self._in_flight == 1)
                if down.done():
                    raise self._lost(down.result(), alone and self._in_flight == 1)
                if stop.done():
                    self._tell_cancelled(session, ident, "the user stopped the call")
                    raise McpCallCancelled
                if loop.time() >= deadline:
                    self._tell_cancelled(session, ident, "timeout")
                    raise McpServerError(
                        "call_timeout",
                        f"no answer within {timeout:g}s, so the call was cancelled. It may have taken effect. "
                        f'If this tool needs longer, set "timeout" (seconds) for {self.cfg.name!r} in mcp.json',
                    )
                # Nothing tells an HTTP client that a server died after accepting
                # a request; a failing ping does, and it ends the connection.
                alone = False
                self._spawn(self._ping(session))
        finally:
            self._in_flight -= 1
            if not sending.done():
                sending.cancel()
                await asyncio.wait({sending}, timeout=1)
            if sending.done() and not sending.cancelled():
                sending.exception()  # retrieved, so asyncio does not print it

    async def _answer(self, sending: asyncio.Task, down: asyncio.Future, alone: bool) -> Any:
        error = asyncio.CancelledError() if sending.cancelled() else sending.exception()
        if error is None:
            return sending.result()
        closed = isinstance(error, (anyio.ClosedResourceError, anyio.BrokenResourceError))
        code = getattr(getattr(error, "error", None), "code", None)
        expired = self.cfg.transport == "http" and str(error) == "Session terminated"
        if expired:
            # HTTP 404: the server no longer knows this session and ran nothing.
            self._ended()
        if closed or expired or code == mcp_types.CONNECTION_CLOSED or isinstance(error, asyncio.CancelledError):
            self._ended()
            await asyncio.wait({down}, timeout=_TEARDOWN * 2)
            if closed or expired:
                raise _NotDelivered
            raise self._lost(down.result() if down.done() else None, alone)
        raise McpServerError("tool_error", self._safe(str(error)) or type(error).__name__)

    def _lost(self, cause: BaseException | None, alone: bool) -> Exception:
        root = root_cause(cause) if cause is not None else None
        if alone and type(root).__name__ in {"ConnectError", "ConnectTimeout"}:
            return _NotDelivered()
        return McpServerError(
            self.snapshot.reason or "lost",
            f"the connection ended during the call: {self.snapshot.error or 'closed'}. The call may have taken effect; "
            "check before repeating it. Wright connects again at the next call",
        )

    async def _ping(self, session: Any) -> None:
        """A lost connection ends the attempt by itself. An error or a slow answer says the server is alive."""
        try:
            await asyncio.wait_for(session.send_ping(), _PING_EVERY)
        except Exception as exc:
            if str(exc) == "Session terminated":
                self._ended()

    def _tell_cancelled(self, session: Any, ident: list[Any], why: str) -> None:
        if not ident or ident[0] is None:
            return

        async def tell() -> None:
            with suppress(Exception):
                await asyncio.wait_for(session.send_notification(mcp_types.ClientNotification(
                    mcp_types.CancelledNotification(
                        method="notifications/cancelled",
                        params=mcp_types.CancelledNotificationParams(requestId=ident[0], reason=why),
                    ))), 2)

        self._spawn(tell())

    def _spawn(self, work: Any) -> None:
        task = asyncio.create_task(work)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    # ---- words ---------------------------------------------------------------

    def _safe(self, text: str) -> str:
        return mask_secrets(redact(text, self.cfg.secrets()))[:_MAX_ERROR_CHARS]

    def _text(self, text: str, output: ServerOutput) -> str:
        said = output.tail()
        return self._safe(f"{text}; it printed:\n{said}" if said else text)

    def _describe(self, error: BaseException | None, output: ServerOutput, *, lost: bool) -> tuple[str, str]:
        reason, text, use_output = describe_failure(error, self.cfg, output, lost=lost)
        return reason, self._text(text, output) if use_output else self._safe(text)


def root_cause(error: BaseException) -> BaseException:
    """The error that explains an exception group: not one that only says a stream was closed."""
    leaves: list[BaseException] = []
    pending = [error]
    while pending:
        item = pending.pop(0)
        inner = getattr(item, "exceptions", None)
        if isinstance(inner, tuple):
            pending.extend(inner)
        else:
            leaves.append(item)
    vague = (asyncio.CancelledError, anyio.ClosedResourceError, anyio.BrokenResourceError)
    return next((item for item in leaves if not isinstance(item, vague)), leaves[0] if leaves else error)


def _first_line(error: BaseException) -> str:
    # Pydantic: "1 validation error for X\nfield\n  Message [type=...]". Keep field and message.
    lines = [line.strip() for line in str(error).splitlines() if line.strip()]
    if len(lines) > 2 and "validation error" in lines[0]:
        return f"{lines[1]}: {lines[2].partition(' [type=')[0]}"
    return lines[0] if lines else type(error).__name__


def describe_failure(
    error: BaseException | None, cfg: Any, output: ServerOutput, *, lost: bool = False,
) -> tuple[str, str, bool]:
    """``(reason code, what happened, whether the server's own output helps)``.

    The codes are what interfaces attach their advice to: config,
    command_not_found, exited, timeout, unreachable, auth_required, protocol, lost.
    """
    root = root_cause(error) if error is not None else None
    if isinstance(root, McpServerError):
        return root.reason, str(root), False
    kind = type(root).__name__
    if cfg.transport == "stdio":
        if output.problem:
            return "protocol", output.problem, False
        if output.exit_code is not None:
            how = f"was ended by signal {-output.exit_code}" if output.exit_code < 0 else f"exited with code {output.exit_code}"
            return "exited", f"the server process {how}", True
        if isinstance(root, OSError) and cfg.cwd is not None and not cfg.cwd.is_dir():
            return "failed", f"the project folder {cfg.cwd} cannot be opened", False
        if isinstance(root, FileNotFoundError):
            hint = "; put the arguments in args" if " " in str(cfg.command).strip() else ""
            return "command_not_found", f"command not found: {cfg.command}{hint}", False
        if isinstance(root, OSError):
            return "command_not_found", f"could not start {cfg.command}: {root.strerror or root}", False
    status = getattr(getattr(root, "response", None), "status_code", None)
    text = str(root) if root is not None else ""
    if status in (401, 403) or kind.startswith("OAuth") or re.search(
        r"\b(?:401|403)\b|Unauthorized|Forbidden|invalid_token", text,
    ):
        return "auth_required", f"the server refused the credentials (HTTP {status})" if status else text or kind, False
    if status is not None:
        return "unreachable", f"HTTP {status} from {mask_mcp_url(cfg.url or '')}", False
    if type(root).__module__.partition(".")[0] in {"httpx", "httpcore"}:
        return "unreachable", f"cannot reach {mask_mcp_url(cfg.url or '')}: {text or kind}", False
    if text == "Session terminated":
        return "unreachable", f"HTTP 404 from {mask_mcp_url(cfg.url or '')}; check the path in the url", False
    if root is None or text == "Connection closed" or isinstance(
        root, (asyncio.CancelledError, anyio.ClosedResourceError, anyio.BrokenResourceError),
    ):
        return "lost" if lost else "protocol", "the server closed the connection", True
    if isinstance(root, (ValueError, RuntimeError)) or kind == "McpError":
        return "protocol", f"not a usable MCP answer: {_first_line(root)}", True
    return "failed", f"{kind}: {_first_line(root)}", True


class _SdkLog(logging.Handler):
    """The SDK's own log, as single masked lines in Wright's log file.

    Without a handler Python prints it to the terminal, over the TUI, with a
    traceback and the message it was about.
    """

    def emit(self, record: logging.LogRecord) -> None:
        logger.info("mcp sdk: %s", mask_secrets(record.getMessage())[:300])


class _RootLog(logging.Handler):
    """Keeps the SDK's calls to ``logging.warning`` off the terminal; other records behave as before."""

    def emit(self, record: logging.LogRecord) -> None:
        if re.search(r"[\\/]mcp[\\/](?:client|shared|os)[\\/]", record.pathname):
            return
        if logging.lastResort is not None and record.levelno >= logging.lastResort.level and len(logging.getLogger().handlers) == 1:
            logging.lastResort.handle(record)


_SDK_LOG = _SdkLog(logging.WARNING)
_ROOT_LOG = _RootLog()


def quiet_sdk_logs() -> None:
    sdk = logging.getLogger("mcp")
    if _SDK_LOG not in sdk.handlers:
        sdk.addHandler(_SDK_LOG)
        sdk.propagate = False
    root = logging.getLogger()
    if not root.handlers:
        root.addHandler(_ROOT_LOG)


__all__ = [
    "McpCallCancelled", "McpConnection", "McpServerError", "Offers", "Snapshot", "describe_failure", "list_offers",
    "quiet_sdk_logs", "root_cause", "watched",
]
