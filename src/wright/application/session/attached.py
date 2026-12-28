"""A session that another Wright process runs, used like one that is open here.

``AttachedSession`` offers the ``service``, ``runtime``, ``publisher`` and
``interactions`` of an ``OpenSession``. The publisher is a copy of the owner's
stream and the service calls the owner by name. When the owner is gone, this
process either continues the session itself, after which all of these simply
use the local one, or follows the process that did. Interfaces keep the same
objects throughout.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

from ...common.errors import coded
from ...core.logger import get_logger
from ...domain.gateway.session_links import (
    LINK_PROTOCOL,
    Channel,
    LinkError,
    LinkRefused,
    SessionLinks,
    SessionOwner,
)
from ...domain.model.workspace.project import ProjectContext
from ..execution.directory import WaitReason, wait_fields
from ..session_runtime.errors import SessionClosedError, SessionUnreachableError
from ..session_runtime.events import UiEventEnvelope
from ..session_runtime.publisher import EventPublisher
from .sharing import SessionOperations, hello, release_name
from .wire import SERVICE_OPERATIONS, pack, unpack, unpack_error

logger = get_logger(__name__)

# Long enough for a loaded machine; a session that does not answer by then says so.
CALL_SECONDS = 20.0
# These may run Git hooks, install a sandbox, read documents or contact servers.
_SLOW_CALL_SECONDS = 600.0
_SLOW = frozenset({
    "add_attachment", "add_document", "change_action", "reconnect_mcp_server", "review_action", "rewind", "sandbox", "set_mcp_server", "take_back",
    "trust_mcp_server", "upload_document",
})
# How long a call waits while the session moves to another process.
MOVE_SECONDS = 15.0
_RETRY_SECONDS = 0.1
# How long a session without an owner is kept for a page that is being loaded again.
_RETURN_SECONDS = 5.0
_IDLE_SECONDS = 1.0

# These name themselves with a command id, so sending them again after the
# connection was lost cannot do anything twice. Reading again is harmless too.
_REPEATABLE = frozenset({
    "submit", "start_plan", "run_user_command", "stop_current", "stop_all", "stop_background", "change_goal", "background_tasks", "cancel_queued", "respond_interaction", "activity", "command_status", "context_usage",
    "history", "mcp_servers", "model_choices", "opened_paths", "project_hooks", "rewind_files", "rewind_points", "session_changes", "skills", "staged_references", "subagent_timeline", "summary", "touch",
    "view",
})

_MOVING = WaitReason("waiting for the session to continue in another Wright process", "queue.moving")

# Why a session ended that must not be continued here, and how to say so.
_REMOVED = {"archived": "notice.session_archived", "deleted": "notice.session_deleted"}


class Link:
    """One connection to the owner, joined to the session's stream."""

    def __init__(self, channel: Channel, owner: SessionOwner, joined: dict[str, Any]) -> None:
        self.channel = channel
        self.owner = owner
        self.joined = joined
        self._lock = threading.Lock()
        self._next = 0
        self._waiting: dict[int, _Answer] | None = {}

    def call(self, target: str, name: str, args: tuple[Any, ...], kwargs: dict[str, Any]) -> dict[str, Any]:
        """Raises ``LinkError`` if the connection ends first; whether the call was done is then unknown."""
        answer = _Answer()
        with self._lock:
            if self._waiting is None:
                raise LinkError("the connection ended")
            self._next += 1
            number = self._next
            self._waiting[number] = answer
        try:
            self.channel.send({
                "call": number, "target": target, "name": name, "args": pack(args), "kwargs": pack(kwargs),
            })
            if not answer.ready.wait(_SLOW_CALL_SECONDS if name in _SLOW else CALL_SECONDS):
                raise coded(
                    SessionUnreachableError(f"the Wright process {self.owner.pid} that runs this session does not answer"),
                    "error.session_no_answer", pid=self.owner.pid,
                )
        finally:
            with self._lock:
                if self._waiting is not None:
                    self._waiting.pop(number, None)
        if answer.message is None:
            raise LinkError("the connection ended")
        return answer.message

    def resolve(self, number: Any, message: dict[str, Any]) -> None:
        with self._lock:
            answer = self._waiting.get(number) if self._waiting is not None else None
        if answer is not None:
            answer.message = message
            answer.ready.set()

    def end(self) -> None:
        with self._lock:
            waiting, self._waiting = self._waiting or {}, None
        self.channel.close()
        for answer in waiting.values():
            answer.ready.set()


class _Answer:
    def __init__(self) -> None:
        self.ready = threading.Event()
        self.message: dict[str, Any] | None = None


def dial(
    links: SessionLinks, owner: SessionOwner, *, interface: str, answers: bool, timeout: float = 5.0,
) -> Link:
    """Join a session where it runs. ``LinkRefused`` is final; after another ``LinkError`` look for the owner again."""
    if owner.protocol != LINK_PROTOCOL:
        raise _other_version(owner, owner.version)
    if not owner.address:
        raise coded(
            LinkRefused(f"session {owner.session_id} is open in the Wright process {owner.pid}, which takes no guests"),
            "error.session_not_shared", session_id=owner.session_id, pid=owner.pid, interface=owner.interface,
        )
    channel = links.connect(owner, timeout=timeout)
    try:
        channel.send(hello(owner.session_id, owner, interface=interface, answers=answers))
        while "joined" not in (message := channel.receive(timeout=timeout)):
            if message.get("refused") == "protocol":
                raise _other_version(owner, str(message.get("version") or owner.version))
            if "state" not in message:
                raise LinkError("the session has just ended there")
    except BaseException:
        channel.close()
        raise
    return Link(channel, owner, message)


def _other_version(owner: SessionOwner, other: str) -> LinkRefused:
    return coded(
        LinkRefused(
            f"session {owner.session_id} is open in another version of Wright "
            f"({other}, process {owner.pid}; this is {release_name()})"
        ),
        "error.session_other_version", session_id=owner.session_id, pid=owner.pid, other=other, own=release_name(),
    )


class AttachedSession:
    """See the module text. ``find_owner`` makes one attempt to go on after the owner is gone.

    It returns a new ``Link``, a local ``OpenSession`` that continues this one,
    or None to try again. ``shown`` says whether somebody here has the session
    in front of them, ``wanted`` whether somebody had a moment ago. It is left
    when it is not wanted, and continued here only if it is shown or asked for.
    """

    def __init__(
        self,
        link: Link,
        *,
        publisher: EventPublisher,
        interactions: Any,
        operations: Callable[[], SessionOperations],
        find_owner: Callable[[AttachedSession], Any],
        wanted: Callable[[], bool] = lambda: True,
        shown: Callable[[], bool] = lambda: True,
        saved_sessions: Callable[..., list[dict[str, Any]]] = lambda limit: [],
    ) -> None:
        self.session_id = link.owner.session_id
        self.execution_root = Path(link.owner.execution_root)
        self.owner = link.owner
        self.local: Any = None
        self.last_activity = time.monotonic()
        self._publisher = publisher
        self._interactions = interactions
        self._operations = operations
        self._find_owner = find_owner
        self._wanted = wanted
        self._shown = shown
        self._waiting = 0  # calls that wait for the session to be usable again
        self.saved_sessions = saved_sessions
        self._link: Link | None = link
        self._bye = ""
        self._state: dict[str, Any] = {}
        self.agent_idle = threading.Event()
        # Guards the fields above; its waiters want the session usable again.
        self._changed = threading.Condition(threading.RLock())
        self.ended = threading.Event()
        # What the dispatcher still has to apply, in order. ``_applying`` is held while it does.
        self._inbox: deque[Any] = deque()
        self._arrived = threading.Event()
        self._applying = threading.RLock()
        self._viewer: bool | None = None
        self.runtime = AttachedRuntime(self)
        self.service = AttachedService(self)
        self._follow(link.joined)
        threading.Thread(target=self._read, args=(link,), name=f"session-link-{self.session_id}", daemon=True).start()
        threading.Thread(target=self._dispatch, name=f"session-events-{self.session_id}", daemon=True).start()

    # As an OpenSession

    @property
    def attached(self) -> bool:
        """Whether another process runs this session now."""
        return self.local is None

    @property
    def publisher(self) -> EventPublisher:
        return self._publisher

    @property
    def interactions(self) -> Any:
        return self._interactions

    @property
    def handle(self) -> Any:
        return getattr(self.local, "handle", None)

    def close(self, *, wait_timeout: float | None = 5) -> bool:
        """Leave a session that runs elsewhere; it goes on there. Closes one that runs here."""
        if self.local is not None:
            return self.local.close(wait_timeout=wait_timeout)
        with self._changed:
            if self.local is None:
                self._finish()
                return True
        return self.local.close(wait_timeout=wait_timeout)

    # Calls

    def call_service(self, name: str, args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
        return self._call(
            "service", name, args, kwargs,
            lambda local: getattr(local.service, name)(*args, **kwargs), again=name in _REPEATABLE,
        )

    def run(self, name: str, /, *args: Any, **kwargs: Any) -> Any:
        """One of the interface's operations, where the session runs."""
        return self._call(
            "interface", name, args, kwargs,
            lambda local: self._operations().table[name](local, *args, **kwargs), again=False,
        )

    def _call(
        self, target: str, name: str, args: tuple[Any, ...], kwargs: dict[str, Any],
        locally: Callable[[Any], Any], *, again: bool,
    ) -> Any:
        self.last_activity = time.monotonic()
        deadline = time.monotonic() + MOVE_SECONDS
        while True:
            link = self._usable_link(deadline)
            if link is None:
                return locally(self.local)
            try:
                answer = link.call(target, name, args, kwargs)
            except LinkError as exc:
                if again:
                    self._lost(link)
                    continue
                raise coded(
                    SessionUnreachableError("the connection to the Wright process that runs this session was lost"),
                    "error.session_link_lost",
                ) from exc
            if "error" in answer:
                raise unpack_error(answer["error"], self._operations().errors if target == "interface" else None)
            return unpack(answer.get("result"))

    def _usable_link(self, deadline: float) -> Link | None:
        """The connection to the owner, or None once the session runs here. Waits while it moves."""
        with self._changed:
            while True:
                if self.local is not None:
                    return None
                if self.ended.is_set():
                    raise coded(SessionClosedError("session is closed"), "error.session_ended")
                if self._link is not None and not self._state.get("closing"):
                    return self._link
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise coded(
                        SessionUnreachableError("the session is moving to another Wright process"),
                        "error.session_moving",
                    )
                self._waiting += 1
                try:
                    self._changed.wait(remaining)
                finally:
                    self._waiting -= 1

    # The mirrored state

    def _mirror(self, state: dict[str, Any]) -> None:
        with self._changed:
            self._state = unpack(state)
            if self._state.get("busy"):
                self.agent_idle.clear()
            else:
                # After the events that came before it, so that the last output is drawn first.
                self._inbox.append(self._settle)
            self._changed.notify_all()
        self._arrived.set()

    def _settle(self) -> None:
        with self._changed:
            if self.local is None and not self._state.get("busy"):
                self.agent_idle.set()

    def value(self, name: str, default: Any = None) -> Any:
        with self._changed:
            return self._state.get(name, default)

    def view(self) -> dict[str, Any]:
        with self._changed:
            view = dict(self._state.get("view") or {})
            moving = self._link is None and not self.ended.is_set()
        if self.ended.is_set():
            view.update(lifecycle="closed", status="closed", execution="idle", active=False, **wait_fields(None))
        elif moving or view.get("lifecycle") != "open":
            view.update(
                lifecycle="open", status="queued", execution="queued", active=True,
                **wait_fields(_MOVING),
            )
        return view

    # Events

    def _follow(self, joined: dict[str, Any]) -> None:
        """Start, or start over, from a view the owner gave."""
        view, pending = unpack(joined["view"]), unpack(joined.get("pending") or [])
        if "state" in joined:
            self._mirror(joined["state"])
        broker = self._interactions
        if broker is not None:
            broker.withdraw()
        self._publisher.follow(
            str(joined["stream_id"]), int(joined["seq"]), active_turn=view["active_turn"], pending=pending,
        )
        for item in pending:
            self._show_request(item)

    def _show_request(self, payload: dict[str, Any]) -> None:
        if self._interactions is not None:
            self._interactions.mirror(str(payload.get("request_id")), payload.get("kind") or "permission", payload)

    def _dispatch(self) -> None:
        """Apply what arrived. Apart from the reader, because listeners call the owner themselves."""
        while not self.ended.is_set() and self.local is None:
            self._arrived.wait(_IDLE_SECONDS)
            self._arrived.clear()
            self._apply_arrived()
            self._tell_viewer()
            if self._link is not None and not self._wanted():
                self.close()

    def _apply_arrived(self, through: int | None = None) -> None:
        with self._applying:
            while self._inbox:
                item = self._inbox[0]
                if through is not None and isinstance(item, UiEventEnvelope) and item.seq > through:
                    return
                self._inbox.popleft()
                try:
                    self._apply(item)
                except Exception:
                    logger.exception("could not show an event of session %s", self.session_id)

    def _apply(self, item: Any) -> None:
        if isinstance(item, UiEventEnvelope):
            if item.seq <= self._publisher.latest_seq:
                return  # part of a view that was taken meanwhile
            if item.type == "interaction.requested":
                self._show_request(item.payload)
            elif item.type == "interaction.resolved" and self._interactions is not None:
                self._interactions.withdraw(str(item.payload.get("request_id")))
            self._publisher.receive(item)
        elif item == "reload":
            link = self._link
            if link is not None:
                joined = link.call("stream", "rejoin", (), {})
                self._follow(joined)
        else:
            item()

    def _tell_viewer(self) -> None:
        """Reminders are only worth sending while someone here sees them."""
        link, viewer = self._link, self._publisher.has_notice_viewer
        if link is not None and viewer != self._viewer:
            try:
                link.channel.send({"viewer": viewer})
                self._viewer = viewer
            except LinkError:
                pass

    def rejoin(self, attach: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
        """As ``SessionService.rejoin``: the view, and events to a new listener from exactly there."""
        deadline = time.monotonic() + MOVE_SECONDS
        while True:
            link = self._usable_link(deadline)
            if link is None:
                return self.local.service.rejoin(attach)
            try:
                with self._applying:
                    joined = link.call("stream", "rejoin", (), {})
                    # Everything up to the view has arrived before it. Apply it before the listener is there.
                    self._apply_arrived(through=int(joined["seq"]))
                    if self._publisher.latest_seq > int(joined["seq"]):
                        continue  # the history was rewritten meanwhile
                    view = unpack(joined["view"])
                    attach(view)
                    return view
            except LinkError:
                self._lost(link)

    # The connection

    def _read(self, link: Link) -> None:
        """Take in what the owner sends; when it is gone, find out how the session continues."""
        while True:
            try:
                while True:
                    self._receive(link, link.channel.receive())
            except LinkError:
                pass
            except Exception:
                logger.exception("reading session %s from its owner failed", self.session_id)
            link.end()
            with self._changed:
                if self._link is link:
                    self._link = None
                self._changed.notify_all()
            if self.ended.is_set():
                return
            self._apply_arrived()
            if self._bye in _REMOVED:
                self._leave(_REMOVED[self._bye], f"the session was {self._bye} in another window")
                return
            found = self._continue()
            if not isinstance(found, Link):
                return
            link = found

    def _receive(self, link: Link, message: dict[str, Any]) -> None:
        if "state" in message:
            # Here and not where an answer is read: a thread that reads it late would bring back an older state.
            self._mirror(message.pop("state"))
        if "event" in message:
            self._inbox.append(UiEventEnvelope.from_dict(message["event"]))
            self._arrived.set()
        elif message.get("reload"):
            self._inbox.append("reload")
            self._arrived.set()
        elif "bye" in message:
            self._bye = str(message["bye"])
        elif "reply" in message:
            link.resolve(message["reply"], message)
        elif "rejoined" in message:
            link.resolve(message.get("call"), message)

    def _lost(self, link: Link) -> None:
        """Do not use this connection again."""
        link.end()
        with self._changed:
            if self._link is link:
                self._link = None

    def _continue(self) -> Link | None:
        """Wait for a new owner, or become it."""
        until = time.monotonic() + _RETURN_SECONDS
        while not self.ended.is_set():
            with self._changed:
                needed = self._waiting > 0 or self._shown()
                if not needed and time.monotonic() >= until and not self.ended.is_set():
                    self._finish()
                    return None
            if not needed:
                time.sleep(_RETRY_SECONDS)
                continue
            try:
                found = self._find_owner(self)
            except Exception as exc:
                logger.warning("session %s cannot go on here", self.session_id, exc_info=True)
                self._leave("notice.session_cannot_continue", str(exc), detail=str(exc))
                return None
            if found is None:
                time.sleep(_RETRY_SECONDS)
            elif isinstance(found, Link):
                return self._joined_again(found)
            else:
                with self._changed:
                    ended = self.ended.is_set()
                    if not ended:
                        self.local = found
                    self._changed.notify_all()
                self._arrived.set()
                if ended:  # closed here while it was being opened
                    found.close(wait_timeout=None)
                else:
                    self._announce_move()
                return None
        return None

    def _announce_move(self) -> None:
        try:
            self._publisher.publish("system.notice", {
                "text": "The Wright process that ran this session has closed. The session goes on here.",
                "code": "notice.session_continues_here", "params": {},
            })
            # Pages read the local state from here on; terminals have drawn everything so far.
            self._publisher.reload_viewers(redraw=False)
        except RuntimeError:
            logger.debug("session %s was closed right after it moved here", self.session_id)

    def _joined_again(self, link: Link) -> Link | None:
        self.owner, self._bye, self._viewer = link.owner, "", None
        with self._applying:
            self._follow(link.joined)
            with self._changed:
                if self.ended.is_set():
                    link.end()
                    return None
                self._link = link
                self._changed.notify_all()
        return link

    def take_over(self) -> str:
        """Publish from here on: the owner is gone and this process continues the session.

        Returns the reply text of the turn that ended with the owner, as far as
        it was shown here.
        """
        publisher = self._publisher
        with self._applying:
            self._apply_arrived()
            if self._interactions is not None:
                self._interactions.withdraw()  # nobody waits for these answers any more
            turn = publisher.display.view()["active_turn"]
            publisher.unfollow()
            if turn is None:
                return ""
            publisher.publish("turn.failed", {
                "run_id": turn.get("run_id") or "", "status": "interrupted", "error": "the Wright process that ran this turn has stopped",
                "code": "error.session_owner_stopped", "params": {},
            }, turn_id=turn.get("turn_id"))
            return str(turn.get("content") or "")

    def _leave(self, code: str = "", text: str = "", **params: str) -> None:
        """The session does not go on here. Say why where it was shown."""
        with self._applying:
            if code and not self.ended.is_set():
                self._publisher.unfollow()
                try:
                    self._publisher.publish("system.notice", {"text": text, "code": code, "params": params})
                except RuntimeError:
                    logger.debug("nobody shows session %s any more", self.session_id)
            with self._changed:
                if not self.ended.is_set():
                    self._finish()

    def _finish(self) -> None:
        """Caller holds ``_changed``."""
        self.ended.set()
        link, self._link = self._link, None
        self._changed.notify_all()
        self._arrived.set()
        if link is not None:
            link.end()
        if self._interactions is not None:
            self._interactions.close()
        self._publisher.close()
        self.agent_idle.set()


class _AttachedRunner:
    """The worker runs elsewhere; here it only tells whether the session is still open."""

    thread = None

    def __init__(self, session: AttachedSession) -> None:
        self._session = session

    @property
    def state(self) -> str:
        return "closed" if self._session.ended.is_set() else "running"

    def join(self, timeout: float | None = None) -> bool:
        return self._session.ended.wait(timeout)


class AttachedService:
    """``SessionService`` for a session that runs elsewhere."""

    def __init__(self, session: AttachedSession) -> None:
        self._session = session
        self._runner = _AttachedRunner(session)

    def __getattr__(self, name: str) -> Any:
        """The operations of the owner, and everything of the local service once there is one."""
        local = self._session.local
        if local is not None:
            return getattr(local.service, name)
        if name in SERVICE_OPERATIONS:
            return lambda *args, **kwargs: self._session.call_service(name, args, kwargs)
        raise AttributeError(name)

    @property
    def session_id(self) -> str:
        return self._session.session_id

    @property
    def runtime(self) -> Any:
        return self._session.runtime

    @property
    def publisher(self) -> EventPublisher:
        return self._session.publisher

    @property
    def interactions(self) -> Any:
        return self._session.interactions

    @property
    def runner(self) -> Any:
        local = self._session.local
        return local.service.runner if local is not None else self._runner

    @property
    def closed(self) -> bool:
        return self.runner.state == "closed"

    @property
    def last_activity(self) -> float:
        local = self._session.local
        return local.service.last_activity if local is not None else self._session.last_activity

    def start(self) -> None:
        """It runs already."""

    def close(self, *, wait_timeout: float | None = None) -> bool:
        return self._session.close(wait_timeout=wait_timeout)

    # Commands carry an id of their own, so that one sent twice is done once.

    def submit(self, prompt: str, command_id: str | None = None, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self._session.call_service("submit", (prompt, command_id or uuid4().hex, *args), kwargs)

    def start_plan(self, prompt: str, command_id: str | None = None, **options: Any) -> dict[str, Any]:
        return self._session.call_service("start_plan", (prompt, command_id or uuid4().hex), options)

    def run_user_command(self, command: str, command_id: str | None = None) -> dict[str, Any]:
        return self._session.call_service("run_user_command", (command, command_id or uuid4().hex), {})

    def stop_current(self, command_id: str | None = None) -> dict[str, Any]:
        return self._session.call_service("stop_current", (command_id or uuid4().hex,), {})

    def stop_all(self, command_id: str | None = None) -> dict[str, Any]:
        return self._session.call_service("stop_all", (command_id or uuid4().hex,), {})

    def respond_interaction(self, command_id: str, request_id: str, answer: Any) -> dict[str, Any]:
        try:
            return self._session.call_service("respond_interaction", (command_id, request_id, answer), {})
        finally:
            # Answered, or no longer waiting. If the owner could not be reached, its next view has it again.
            if self._session.local is None and self.interactions is not None:
                self.interactions.withdraw(request_id)

    # Read from the mirrored state, so that a status line costs no call.

    def view(self) -> dict[str, Any]:
        local = self._session.local
        return local.service.view() if local is not None else self._session.view()

    def summary(self) -> dict[str, Any]:
        local = self._session.local
        return local.service.summary() if local is not None else self._session.view()

    def queued_messages(self) -> list[dict[str, Any]]:
        local = self._session.local
        return local.service.queued_messages() if local is not None else list(self._session.value("queued") or [])

    def is_evictable(self) -> bool:
        local = self._session.local
        return local.service.is_evictable() if local is not None else bool(self._session.value("evictable"))

    def rejoin(self, attach: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
        return self._session.rejoin(attach)

    def list_saved_sessions(self, limit: int = 12) -> list[dict[str, Any]]:
        return list(self._session.saved_sessions(limit=limit))

    def touch(self) -> None:
        local = self._session.local
        if local is not None:
            local.service.touch()
        else:
            self._session.last_activity = time.monotonic()


class AttachedRuntime:
    """The parts of ``WrightRuntime`` that interfaces read."""

    # Nothing here starts jobs; the owner does.
    resumed = True

    def __init__(self, session: AttachedSession) -> None:
        self._session = session
        self._state = AttachedState(session)

    def __getattr__(self, name: str) -> Any:
        local = self._session.local
        if local is not None:
            return getattr(local.runtime, name)
        raise AttributeError(name)

    @property
    def session_state(self) -> Any:
        local = self._session.local
        return local.runtime.session_state if local is not None else self._state

    @property
    def agent_idle(self) -> threading.Event:
        local = self._session.local
        return local.runtime.agent_idle if local is not None else self._session.agent_idle

    @property
    def publisher(self) -> EventPublisher:
        return self._session.publisher

    @property
    def interaction_broker(self) -> Any:
        return self._session.interactions

    @property
    def project_context(self) -> ProjectContext:
        local = self._session.local
        if local is not None:
            return local.runtime.project_context
        view = self._session.view()
        return ProjectContext(
            project_root=Path(view["project_root"]), execution_root=Path(view["execution_root"]),
            environment=view["environment"], base_commit=view.get("base_commit"), branch_name=view.get("branch_name"),
            base_branch=view.get("base_branch"),
        )


class AttachedState:
    """The parts of ``Session`` that interfaces read. The records themselves stay with the owner."""

    message_records: tuple[Any, ...] = ()
    turns: tuple[Any, ...] = ()

    def __init__(self, session: AttachedSession) -> None:
        self._session = session

    def _field(self, name: str, default: Any = None) -> Any:
        return self._session.view().get(name, default)

    @property
    def session_id(self) -> str:
        return self._session.session_id

    @property
    def authorization(self) -> Any:
        return SimpleNamespace(
            interaction_mode=str(self._field("interaction_mode", "agent")),
            permission_mode=str(self._field("permission_mode", "default")),
        )

    @property
    def plan_manager(self) -> Any:
        return SimpleNamespace(snapshot=lambda: self._session.value("plan"))

    @property
    def model_name(self) -> str:
        return str(self._field("model") or "")

    @property
    def environment(self) -> str:
        return str(self._field("environment", "local"))

    @property
    def execution_mode(self) -> str:
        return str(self._field("execution_mode", "sandbox"))

    @property
    def workspace_dir(self) -> Path:
        return Path(self._field("workspace_dir") or self._session.execution_root)

    @property
    def project_root(self) -> Path:
        return Path(self._field("project_root") or self.workspace_dir)

    @property
    def context_tokens(self) -> int:
        return int(self._field("context_tokens") or 0)

    def display_title(self) -> str:
        return str(self._session.value("title") or "")

    def get_cwd(self) -> str:
        return str(self._session.value("cwd") or self.workspace_dir)

    def current_run_status(self) -> str:
        return str(self._field("run_status") or "idle")

    def history_items(self) -> list[dict[str, Any]]:
        return self._session.service.history()


__all__ = ["AttachedSession", "Link", "dial"]
