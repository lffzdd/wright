"""Serve the Agent Client Protocol (version 1) to one client over standard input and output.

The client is the editor that started this process. It shows the conversation
and answers permission requests; tools, permissions and the sandbox stay here.
When the client goes away, its sessions and their commands end with it.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import signal
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any
from uuid import uuid4

from ...application.composition.runtime import RuntimeConfig, assemble_runtime
from ...application.composition.stores import directory_coordinator
from ...application.session.directory import (
    SHUTDOWN_WAIT_SECONDS,
    SessionDirectory,
    SessionDirectoryError,
)
from ...application.session.service import SessionServiceError
from ...application.session_runtime.publisher import EventPublisher
from ...application.workspace.catalog import WorkspaceCatalog
from ...core.logger import get_logger
from ...core.paths import project_id
from ...domain.model.llm.catalog import ModelRouteError
from ..i18n import error_text, t
from ..interaction import InteractionBroker
from ..session_operations import session_operations
from .connection import (
    AUTH_REQUIRED,
    CANCELLED,
    INTERNAL_ERROR,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    NOT_FOUND,
    Connection,
    RpcError,
    claim_standard_streams,
)
from .requests import (
    directory_field,
    invalid,
    read_mcp_servers,
    read_prompt,
    text_field,
)
from .session import AcpSession, ClientFeatures

logger = get_logger(__name__)

PROTOCOL_VERSION = 1
_CAPACITY = 64
_EXIT_SECONDS = 12.0

Json = dict[str, Any]


class _Reply:
    """A result, and what may only be sent after it."""

    def __init__(self, result: Json, then: Callable[[], None]) -> None:
        self.result = result
        self.then = then


class AcpServer:
    def __init__(self, args: argparse.Namespace, source: int, sink: int) -> None:
        self._args = args
        self._stopping = threading.Event()
        self._connection = Connection(source, sink, on_lost=self._stopping.set)
        self._features: ClientFeatures | None = None
        self._coordinator = directory_coordinator()
        self._lock = threading.RLock()
        self._directories: dict[Path, SessionDirectory] = {}
        self._sessions: dict[str, AcpSession] = {}
        self._workers: set[threading.Thread] = set()
        self._supplied: dict[str, dict[str, Json]] = {}  # MCP servers of the sessions being opened
        self._inline = {
            "initialize": self._initialize,
            "authenticate": self._authenticate,
            "session/set_mode": self._set_mode,
            "session/set_config_option": self._set_option,
        }
        # These start or stop runtimes, which can take seconds; other messages must not wait for them.
        self._slow = {
            "session/new": self._new,
            "session/load": self._load,
            "session/resume": self._resume,
            "session/list": self._list,
            "session/close": self._close,
        }

    # Life of the process

    def serve(self) -> None:
        threading.Thread(target=self._read, name="acp-reader", daemon=True).start()
        for name in ("SIGTERM", "SIGINT", "SIGHUP"):
            if hasattr(signal, name):
                signal.signal(getattr(signal, name), lambda *_: self._stopping.set())
        while not self._stopping.wait(0.5):  # a bounded wait lets Windows deliver signals
            pass
        self._shutdown()

    def _read(self) -> None:
        try:
            for message in self._connection.messages():
                self._receive(message)
        except Exception:
            logger.exception("reading from the ACP client failed")
        finally:
            self._stopping.set()

    def _shutdown(self) -> None:
        """End every session and its commands, even if one of them does not cooperate."""
        guard = threading.Timer(_EXIT_SECONDS, os._exit, args=(1,))
        guard.daemon = True
        guard.start()
        deadline = time.monotonic() + SHUTDOWN_WAIT_SECONDS
        for directory in list(self._directories.values()):
            directory.begin_shutdown()
        with self._lock:
            workers = list(self._workers)
        for worker in workers:  # a session that is still opening has to exist before it can be closed
            worker.join(max(0.0, deadline - time.monotonic()))
        for directory in list(self._directories.values()):
            directory.shutdown(deadline=deadline)
        self._connection.close(1.0)

    # Messages

    def _receive(self, message: Any) -> None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            self._connection.respond_error(None, RpcError(INVALID_REQUEST, "Invalid request"))
            return
        method, request_id = message.get("method"), message.get("id")
        if method is None and ("result" in message or "error" in message):
            self._connection.settle(message)
            return
        if not isinstance(method, str) or type(request_id) not in (str, int, type(None)):
            self._connection.respond_error(None, RpcError(INVALID_REQUEST, "Invalid request"))
            return
        params = message.get("params", {})
        if "id" not in message:
            self._notified(method, params)
        elif self._features is None and method != "initialize":
            self._connection.respond_error(request_id, RpcError(INVALID_REQUEST, "initialize comes first"))
        elif method == "session/prompt":
            self._answer(request_id, lambda values: self._prompt(request_id, values), params)
        elif method in self._inline:
            self._answer(request_id, self._inline[method], params)
        elif method in self._slow:
            self._start(request_id, self._slow[method], params)
        else:
            self._connection.respond_error(request_id, RpcError(METHOD_NOT_FOUND, f"Method not found: {method}"))

    def _notified(self, method: str, params: Any) -> None:
        if not isinstance(params, dict):
            return
        if method == "session/cancel":
            session = self._sessions.get(str(params.get("sessionId")))
            if session is not None:
                session.cancel()
        elif method == "$/cancel_request" and params.get("requestId") is not None:
            for session in list(self._sessions.values()):
                if session.cancel(params["requestId"]):
                    return

    def _start(self, request_id: Any, handler: Callable[[Json], Any], params: Any) -> None:
        def work() -> None:
            try:
                self._answer(request_id, handler, params)
            finally:
                with self._lock:
                    self._workers.discard(threading.current_thread())

        worker = threading.Thread(target=work, name="acp-request", daemon=True)
        with self._lock:
            self._workers.add(worker)
        worker.start()

    def _answer(self, request_id: Any, handler: Callable[[Json], Any], params: Any) -> None:
        try:
            if not isinstance(params, dict):
                raise invalid("params must be an object")
            result = handler(params)
        except RpcError as exc:
            self._connection.respond_error(request_id, exc)
        except Exception as exc:
            logger.exception("ACP request failed")
            self._connection.respond_error(request_id, RpcError(INTERNAL_ERROR, error_text(exc) or type(exc).__name__))
        else:
            if isinstance(result, _Reply):
                self._connection.respond(request_id, result.result)
                result.then()
            elif result is not None:
                self._connection.respond(request_id, result)

    # Methods

    def _initialize(self, params: Json) -> Json:
        if type(params.get("protocolVersion")) is not int:
            raise invalid("protocolVersion must be an integer")
        self._features = ClientFeatures.read(params.get("clientCapabilities"))
        logins = [{
            "id": "chatgpt", "type": "terminal", "name": t("acp.login"), "description": t("acp.login.hint"),
            "args": ["--chatgpt-login"],
        }] if self._features.terminal_login else []
        try:
            release = version("wright")
        except PackageNotFoundError:
            release = "0"
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "agentInfo": {"name": "wright", "title": "Wright", "version": release},
            "agentCapabilities": {
                "loadSession": True,
                "promptCapabilities": {"image": True, "audio": False, "embeddedContext": True},
                "mcpCapabilities": {"http": True, "sse": True},
                "sessionCapabilities": {"list": {}, "resume": {}, "close": {}},
            },
            "authMethods": logins,
        }

    def _authenticate(self, _params: Json) -> Json:
        # The only method runs in a terminal of its own, so there is nothing to do here.
        raise invalid("unknown authentication method")

    def _new(self, params: Json) -> _Reply:
        root, servers = directory_field(params, "cwd"), read_mcp_servers(params)
        session = self._open(root, uuid4().hex[:12], servers, resume=False)
        return _Reply({"sessionId": session.session_id, **session.describe()}, session.announce)

    def _load(self, params: Json) -> _Reply:
        session = self._reopen(params)
        session.replay()
        return _Reply(session.describe(), session.announce)

    def _resume(self, params: Json) -> _Reply:
        session = self._reopen(params)
        return _Reply(session.describe(), session.announce)

    def _reopen(self, params: Json) -> AcpSession:
        session_id = text_field(params, "sessionId")
        root, servers = directory_field(params, "cwd"), read_mcp_servers(params)
        current = self._sessions.get(session_id)
        if current is not None:
            if current.busy:
                raise RpcError(INVALID_REQUEST, "the session is running")
            self._end(session_id)
        return self._open(root, session_id, servers, resume=True)

    def _list(self, params: Json) -> Json:
        if params.get("cursor") is not None:
            raise invalid("unknown cursor")  # everything fits on the first page
        if params.get("cwd") is not None:
            roots = [directory_field(params, "cwd")]
        else:
            known = [
                Path(str(item["root"])) for item in WorkspaceCatalog().list_projects()["projects"] if item["exists"]
            ]
            roots = list(dict.fromkeys([*self._directories, *known]))
        sessions = []
        for root in roots:
            try:
                rows = self._directory(root).list_sessions()
            except SessionDirectoryError as exc:
                logger.warning("could not list the sessions of %s: %s", root, exc)
                continue
            for row in rows:
                if row.get("recoverable") is False:
                    continue
                entry = {"sessionId": row["session_id"], "cwd": str(root)}
                if row.get("user_goal"):
                    entry["title"] = row["user_goal"]
                with contextlib.suppress(KeyError, TypeError, ValueError):
                    saved = datetime.strptime(row["saved_at"], "%Y-%m-%d %H:%M:%S")
                    entry["updatedAt"] = saved.astimezone().isoformat()
                sessions.append(entry)
        sessions.sort(key=lambda entry: entry.get("updatedAt", ""), reverse=True)
        return {"sessions": sessions}

    def _close(self, params: Json) -> Json:
        self._end(text_field(params, "sessionId"))
        return {}

    def _prompt(self, request_id: Any, params: Json) -> None:
        session = self._session(params)
        text, images = read_prompt(params, session.opened.execution_root)
        session.prompt(request_id, text, images)

    def _set_mode(self, params: Json) -> Json:
        self._session(params).set_mode(text_field(params, "modeId"))
        return {}

    def _set_option(self, params: Json) -> Json:
        session = self._session(params)
        session.set_option(text_field(params, "configId"), params.get("value"))
        return {"configOptions": session.config_options()}

    # Sessions

    def _session(self, params: Json) -> AcpSession:
        session_id = text_field(params, "sessionId")
        session = self._sessions.get(session_id)
        if session is None or session.service.closed:
            raise RpcError(NOT_FOUND, "Session not found", {"sessionId": session_id})
        return session

    def _directory(self, root: Path) -> SessionDirectory:
        with self._lock:
            directory = self._directories.get(root)
            if directory is None:
                directory = self._directories[root] = SessionDirectory(
                    root, capacity=_CAPACITY, base_args=self._args,
                    assemble=self._assemble, coordinator=self._coordinator,
                    interface="acp", operations=session_operations,
                    answers=self._features is not None and self._features.forms,
                )
            return directory

    def _open(self, root: Path, session_id: str, servers: dict[str, Json], *, resume: bool) -> AcpSession:
        if self._stopping.is_set():
            raise RpcError(CANCELLED, "Wright is shutting down")
        assert self._features is not None
        publisher = EventPublisher(project_id=project_id(root), session_id=session_id)
        self._supplied[session_id] = servers
        try:
            opened = self._directory(root).open(
                environment=getattr(self._args, "environment", None),
                model=None if resume else getattr(self._args, "model", None),
                resume=session_id if resume else None,
                session_id=None if resume else session_id,
                interaction_broker=InteractionBroker(publisher), publisher=publisher,
            )
        except BaseException as exc:
            self._supplied.pop(session_id, None)
            if isinstance(exc, SessionDirectoryError):
                raise self._opening_error(exc, session_id) from exc
            raise
        # The servers stay on record: a session that runs elsewhere may continue here later.
        session = AcpSession(self._connection, opened, self._features, own_servers=tuple(servers))
        self._sessions[session.session_id] = session
        return session

    def _assemble(self, config: RuntimeConfig, **options: Any) -> Any:
        """A runtime with the client's MCP servers and without the project's schedules.

        Due schedules belong to a host that stays open, not to an editor's session.
        """
        servers = self._supplied.get(str(options.get("session_id")), {})
        return assemble_runtime(replace(config, mcp_servers=servers), start_automation=False, **options)

    def _opening_error(self, exc: SessionDirectoryError, session_id: str) -> RpcError:
        if exc.kind == "not_found":
            return RpcError(NOT_FOUND, error_text(exc), {"sessionId": session_id})
        cause = exc.__cause__.__cause__ if exc.__cause__ is not None else None
        if isinstance(cause, ModelRouteError) and self._features is not None and self._features.terminal_login:
            return RpcError(AUTH_REQUIRED, error_text(exc))
        return RpcError(INTERNAL_ERROR, error_text(exc))

    def _end(self, session_id: str) -> None:
        session = self._sessions.pop(session_id, None)
        self._supplied.pop(session_id, None)
        if session is None:
            return
        session.leave()
        try:
            self._directory(session.opened.runtime.project_context.project_root).close(session_id)
        except SessionServiceError as exc:
            logger.warning("closing session %s failed: %s", session_id, exc)


def run_acp(args: argparse.Namespace) -> None:
    source, sink = claim_standard_streams()
    AcpServer(args, source, sink).serve()


__all__ = ["AcpServer", "run_acp"]
