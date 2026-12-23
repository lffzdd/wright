"""Let other Wright processes of the same user use the sessions this one runs.

Each connection follows one session: the caller gets its view once, then the
same numbered events every interface here gets, and calls named operations.
Nothing here decides anything. Permission checks, the interaction mailbox and
command de-duplication stay in ``SessionService``.
"""

from __future__ import annotations

import contextlib
import hmac
import os
import queue
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from typing import Any
from uuid import uuid4

from ...core.logger import get_logger
from ...domain.gateway.session_links import (
    LINK_PROTOCOL,
    Channel,
    ChannelListener,
    LinkError,
    LinkRefused,
    SessionClaim,
    SessionLinks,
    SessionOwner,
)
from ..session_runtime.errors import SessionServiceError
from .wire import SERVICE_OPERATIONS, pack, pack_error, unpack

logger = get_logger(__name__)

# A caller this many messages behind is disconnected; it comes back for the current state.
_BACKLOG = 5_000
_HELLO_SECONDS = 5.0
_STATE_SECONDS = 0.25
# How long the last events may take to reach the callers when a session ends.
_FAREWELL_SECONDS = 1.0


def release_name() -> str:
    try:
        return version("wright")
    except PackageNotFoundError:
        return "0"


@dataclass(frozen=True)
class SessionOperations:
    """What an interface offers on an open session besides the service's own methods."""

    table: Mapping[str, Callable[..., Any]] = field(default_factory=dict)
    # Its error types, so that the caller gets the same one.
    errors: Mapping[str, type[Exception]] = field(default_factory=dict)


@dataclass(frozen=True)
class Caller:
    """Who is on the other end, as it describes itself."""

    interface: str
    pid: int
    # Whether a person there can answer questions.
    answers: bool


class _Viewer:
    """One caller's place in the event stream, and whether someone there sees notices."""

    def __init__(self, send: Callable[[dict[str, Any]], None]) -> None:
        self._send = send
        self.receives_notices = False

    def __call__(self, event: Any) -> None:
        self._send({"reload": True} if event is None else {"event": event.to_dict()})


def shared_state(opened: Any) -> dict[str, Any]:
    """What a caller mirrors besides the events: everything a status line or a menu reads."""
    service, runtime = opened.service, opened.runtime
    state = runtime.session_state
    queued = service.queued_messages()
    return pack({
        "view": service.view(),
        "queued": queued,
        "busy": service.busy,
        "evictable": service.is_evictable(),
        "title": state.display_title(),
        "cwd": str(state.get_cwd()),
        "plan": state.plan_manager.snapshot(),
        "closing": service.runner.state in {"closing", "closed"},
    })


class _Shared:
    def __init__(self, opened: Any, claim: SessionClaim, token: str) -> None:
        self.opened = opened
        self.claim = claim
        self.token = token
        self.callers: list[_Connection] = []
        self.reason = "closed"


class SessionSharing:
    """The callers of every session one directory runs."""

    def __init__(
        self, links: SessionLinks, *, interface: str, operations: Callable[[], SessionOperations],
    ) -> None:
        self._links = links
        self._interface = interface
        self._operations = operations
        self._lock = threading.RLock()
        self._listener: ChannelListener | None = None
        self._shared: dict[str, _Shared] = {}
        self._ticker: threading.Thread | None = None

    def share(self, opened: Any, claim: SessionClaim, *, automation: bool) -> None:
        """Tell other processes where the session is. It works without callers if that fails."""
        session_id = opened.session_id
        address = ""
        with self._lock:
            try:
                address = self._listen().address
            except LinkError:
                logger.warning("other Wright processes cannot join sessions of this one", exc_info=True)
            shared = self._shared[session_id] = _Shared(opened, claim, uuid4().hex + uuid4().hex)
        opened.service.callers = lambda: self.callers(session_id)
        try:
            claim.publish(SessionOwner(
                session_id=session_id, pid=os.getpid(), interface=self._interface,
                execution_root=str(opened.execution_root), address=address, token=shared.token,
                version=release_name(), started_at=datetime.now(timezone.utc).isoformat(), automation=automation,
            ))
        except OSError:
            logger.warning("could not record where session %s runs", session_id, exc_info=True)

    def callers(self, session_id: str) -> list[Caller]:
        with self._lock:
            shared = self._shared.get(session_id)
            return [item.caller for item in shared.callers if item.caller is not None] if shared is not None else []

    def expect_end(self, session_id: str, reason: str) -> None:
        """Say why the session is about to end, for callers that should not continue it."""
        with self._lock:
            if session_id in self._shared:
                self._shared[session_id].reason = reason

    def end(self, session_id: str) -> None:
        """The session is closed and saved here. Callers hear it, then may open it themselves."""
        with self._lock:
            shared = self._shared.pop(session_id, None)
            callers = list(shared.callers) if shared is not None else []
            listener = None
            if not self._shared:
                listener, self._listener = self._listener, None
        for caller in callers:
            caller.dismiss(shared.reason)
        deadline = time.monotonic() + _FAREWELL_SECONDS
        for caller in callers:
            caller.wait(max(0.0, deadline - time.monotonic()))
        if listener is not None:
            listener.close()

    def _listen(self) -> ChannelListener:
        if self._listener is None:
            self._listener = self._links.listen()
            threading.Thread(
                target=self._listener.serve, args=(self._accept,), name="wright-session-links", daemon=True,
            ).start()
        return self._listener

    def _accept(self, channel: Channel) -> None:
        threading.Thread(target=self._serve, args=(channel,), name="wright-session-caller", daemon=True).start()

    def _serve(self, channel: Channel) -> None:
        try:
            hello = channel.receive(timeout=_HELLO_SECONDS)
            shared, refusal = self._admit(hello)
            if shared is None:
                channel.send({"refused": refusal, "protocol": LINK_PROTOCOL, "version": release_name()})
                return
            connection = _Connection(channel, shared, self._operations)
            if hello.get("ask"):
                connection.answer_once(str(hello["ask"]))
                return
            connection.caller = Caller(
                interface=str(hello.get("interface") or ""), pid=int(hello.get("pid") or 0),
                answers=bool(hello.get("answers")),
            )
            with self._lock:
                if self._shared.get(shared.opened.session_id) is not shared:
                    channel.send({"refused": "closed"})
                    return
                shared.callers.append(connection)
                self._start_ticker()
            try:
                connection.run()
            finally:
                with self._lock:
                    shared.callers.remove(connection)
        except LinkError as exc:
            logger.debug("a session caller left: %s", exc)
        except Exception:
            logger.exception("serving a session caller failed")
        finally:
            channel.close()

    def _admit(self, hello: dict[str, Any]) -> tuple[_Shared | None, str]:
        """The version comes first: another one may mean something else by every other field."""
        if hello.get("protocol") != LINK_PROTOCOL:
            return None, "protocol"
        with self._lock:
            shared = self._shared.get(str(hello.get("session_id")))
        token = str(hello.get("token") or "")
        if shared is None or not hmac.compare_digest(token.encode(), shared.token.encode()):
            return None, "closed"
        return shared, ""

    def _start_ticker(self) -> None:
        if self._ticker is None:
            self._ticker = threading.Thread(target=self._push_state, name="wright-session-state", daemon=True)
            self._ticker.start()

    def _push_state(self) -> None:
        """Send changes that no event announces. Ends with the last caller."""
        while True:
            time.sleep(_STATE_SECONDS)
            with self._lock:
                groups = [(shared, list(shared.callers)) for shared in self._shared.values() if shared.callers]
                if not groups:
                    self._ticker = None
                    return
            for shared, callers in groups:
                try:
                    for caller in callers:
                        caller.push_state()
                except Exception:
                    logger.warning("could not read the state of %s", shared.claim.session_id, exc_info=True)


class _Connection:
    def __init__(self, channel: Channel, shared: _Shared, operations: Callable[[], SessionOperations]) -> None:
        self.caller: Caller | None = None
        self._channel = channel
        self._opened = shared.opened
        self._operations = operations
        self._outgoing: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=_BACKLOG)
        self._state_lock = threading.Lock()
        self._state: dict[str, Any] = {}
        self._viewer = _Viewer(self._send)
        self._written = threading.Event()

    # Out

    def _send(self, message: dict[str, Any]) -> None:
        try:
            self._outgoing.put_nowait(message)
        except queue.Full:
            # Leaving events out would show a wrong conversation; the caller joins again instead.
            self._channel.close()

    def _write(self) -> None:
        try:
            while (message := self._outgoing.get()) is not None:
                self._channel.send(message)
        except LinkError:
            pass
        except Exception:
            logger.exception("could not write to a session caller")
        finally:
            self._written.set()
            self._channel.close()

    def dismiss(self, reason: str) -> None:
        self._send({"bye": reason})
        with contextlib.suppress(queue.Full):
            self._outgoing.put_nowait(None)

    def wait(self, timeout: float) -> None:
        self._written.wait(timeout)

    def push_state(self) -> None:
        with self._state_lock:
            state = shared_state(self._opened)
            if state != self._state:
                self._state = state
                self._send({"state": state})

    def _reply(self, message: dict[str, Any]) -> None:
        """An answer carries the state after it, so the caller never reads an older one."""
        with self._state_lock:
            try:
                self._state = message["state"] = shared_state(self._opened)
            except Exception:
                logger.debug("the session is closing", exc_info=True)
            self._send(message)

    # In

    def answer_once(self, name: str) -> None:
        """One question without following the session, as for a session list."""
        if name != "summary":
            raise LinkError("unknown question")
        self._channel.send({"answer": pack(self._opened.service.summary())})

    def run(self) -> None:
        """Serve the caller until it leaves."""
        publisher = self._opened.publisher
        threading.Thread(target=self._write, name="wright-session-writer", daemon=True).start()
        sink_id = self._join("joined")
        try:
            while True:
                message = self._channel.receive()
                if "viewer" in message:
                    self._viewer.receives_notices = bool(message["viewer"])
                elif "call" in message:
                    threading.Thread(
                        target=self._call, args=(message,), name="wright-session-call", daemon=True,
                    ).start()
        finally:
            publisher.remove_sink(sink_id)
            with contextlib.suppress(queue.Full):  # a full queue means the writer is not waiting
                self._outgoing.put_nowait(None)

    def _join(self, kind: str, call: int | None = None) -> str:
        """Send the view and follow the stream from exactly there."""
        opened, sink = self._opened, []

        def attach(view: dict[str, Any]) -> None:
            publisher = opened.publisher
            message = {
                kind: True, "view": pack(view), "stream_id": publisher.stream_id, "seq": publisher.latest_seq,
                "pending": pack(opened.interactions.snapshot() if opened.interactions is not None else []),
                "state": shared_state(opened),
            }
            if call is not None:
                message["call"] = call
            else:
                sink.append(publisher.add_sink(self._viewer))
            self._send(message)

        opened.service.rejoin(attach)
        # The ticker may have read an older state meanwhile and sent it after this one.
        self._state = {}
        return sink[0] if sink else ""

    def _call(self, message: dict[str, Any]) -> None:
        number = message["call"]
        operations = SessionOperations()
        try:
            name, target = str(message.get("name")), message.get("target")
            args, kwargs = unpack(message.get("args") or []), unpack(message.get("kwargs") or {})
            if target == "stream" and name == "rejoin":
                self._join("rejoined", number)
                return
            if target == "service" and name in SERVICE_OPERATIONS:
                result = getattr(self._opened.service, name)(*args, **kwargs)
            elif target == "interface":
                operations = self._operations()
                if name not in operations.table:
                    raise SessionServiceError(f"unknown session operation: {name}")
                result = operations.table[name](self._opened, *args, **kwargs)
            else:
                raise SessionServiceError(f"unknown session operation: {name}")
            self._reply({"reply": number, "result": pack(result)})
        except Exception as exc:
            self._reply({"reply": number, "error": pack_error(exc, operations.errors)})


def hello(session_id: str, owner: SessionOwner, **fields: Any) -> dict[str, Any]:
    return {
        "protocol": LINK_PROTOCOL, "version": release_name(), "session_id": session_id, "token": owner.token,
        "pid": os.getpid(), **fields,
    }


def ask_summary(links: SessionLinks, owner: SessionOwner, *, timeout: float) -> dict[str, Any]:
    """The summary of a session another process runs."""
    if owner.protocol != LINK_PROTOCOL or not owner.address:
        raise LinkRefused("the owner cannot be asked")
    channel = links.connect(owner, timeout=timeout)
    try:
        channel.send(hello(owner.session_id, owner, ask="summary"))
        answer = channel.receive(timeout=timeout).get("answer")
    finally:
        channel.close()
    if not isinstance(answer, dict):
        raise LinkError("the owner did not answer")
    return unpack(answer)


__all__ = ["Caller", "SessionOperations", "SessionSharing", "ask_summary", "hello", "release_name", "shared_state"]
