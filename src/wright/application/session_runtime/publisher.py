"""Publish, retain, and fan out one session's event stream."""

from __future__ import annotations

import queue
import threading
from collections import deque
from collections.abc import Callable
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from ...domain.model.session import Session
from .events import (
    UI_EVENT_TYPES,
    UI_EVENT_VERSION,
    EventScope,
    SessionEvents,
    UiEventEnvelope,
    _json_value,
    model_turn_started,
    notice_display,
    notice_text,
    validate_session_status,
)
from .live_resources import RuntimeResources
from .tool_projection import public_tool_result, tool_phase

_NOTICE_EVENTS = frozenset({"system.notice", "system.checkpoint_error", "command.rejected"})
_MAX_NOTICES = 50


def _elapsed_ms(since: str, until: str) -> int | None:
    """Milliseconds between two event timestamps, or None when they do not run forward."""
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    started, ended = (
        (datetime.fromisoformat(value) - epoch) // timedelta(milliseconds=1) for value in (since, until)
    )
    return ended - started if ended >= started else None


def _permission_decision(status: str, choice: str) -> str | None:
    """What an answered permission request amounted to, or None while it says nothing."""
    if status == "cancelled":
        return "abort"
    if status == "denied" or choice == "deny":
        return "deny"
    if status != "approved" and not choice.startswith("allow"):
        return None
    if choice.startswith("allow_session"):
        return "session"
    return "always" if choice.startswith("allow") and not choice.startswith("allow_once") else "allow"


def _fold_tool(tools: dict[str, dict[str, Any]], event: UiEventEnvelope) -> None:
    """Move one call on by one event; output keeps the phase the call had."""
    payload = event.payload
    call_id = str(payload.get("call_id") or "")
    tool = tools.setdefault(call_id, {"call_id": call_id})
    if event.type == "tool.output":
        tool["output"] = str(tool.get("output") or "") + str(payload.get("output") or "")
        return
    tool.update(payload)
    phase = event.type.removeprefix("tool.")
    if event.type == "tool.finished":
        phase = "succeeded" if payload.get("ok", True) else "failed"
    tool["phase"] = tool_phase(phase)


def _opening_item(event: UiEventEnvelope) -> dict[str, Any]:
    """What a turn starts with: the person's message, or what woke the agent."""
    payload, turn = event.payload, event.turn_id or event.event_id
    if isinstance(wake := payload.get("wake"), dict):
        return {"id": f"{turn}:wake", "turn_id": event.turn_id, "kind": "wake", **wake}
    return {
        "id": f"{turn}:user", "turn_id": event.turn_id, "kind": "text", "role": "user",
        "text": str(payload.get("prompt") or ""), "attachments": list(payload.get("attachments") or []),
    }


class DisplayFold:
    """Fold of UI events used only to rebuild the current view.

    Completed conversation history stays on the session. This object keeps
    the active root turn, child-agent progress, the current turn's notices and
    the latest usage sample. ``web/src/reducer.ts`` folds the same events in an
    open page; ``web/src/live-fold-contract.json`` keeps the two alike, so a
    reload shows what the page showed.
    """

    def __init__(self) -> None:
        self.root: dict[str, Any] | None = None
        self.user_command: dict[str, Any] | None = None
        self.agents: dict[str, dict[str, Any]] = {}
        self.request_usage: dict[str, Any] | None = None
        self.task_usage: dict[str, Any] | None = None
        self.context_tokens: int | None = None
        self.context_limit: int | None = None
        self.notices: list[dict[str, Any]] = []
        # Questions asked beside the conversation; they outlive turns and are not part of any.
        self.asides: list[dict[str, Any]] = []
        self._pending: dict[str, dict[str, Any]] = {}
        self.published_turns: set[str] = set()
        self.published_runs: set[str] = set()
        self._seeded = False

    def apply(self, event: UiEventEnvelope) -> None:
        payload = event.payload
        depth = int(payload.get("agent_depth") or 0)
        task_id = str(payload.get("agent_task_id") or "")
        if event.type == "task.updated" and payload.get("type") == "agent_task":
            # A nested spawn arrives scoped to its parent child; it is still its own task.
            self._apply_agent_task(payload)
            return
        if event.type == "interaction.requested":
            self._pending[str(payload.get("request_id") or "")] = payload
        elif event.type == "interaction.resolved":
            self._resolve_interaction(event)
        elif depth > 0 or task_id:
            self._apply_agent(event, task_id or "child", depth)
            return
        if event.type.startswith("aside."):
            self._fold_aside(event.type, payload)
            return
        if event.type.startswith("user_command."):
            self._fold_user_command(event.type, payload)
            return
        if event.type in _NOTICE_EVENTS:
            self._add_notice(event)
        if event.type in {"turn.completed", "turn.failed", "turn.cancelled"}:
            if event.turn_id:
                self.published_turns.add(event.turn_id)
            run_id = str(payload.get("run_id") or "")
            if run_id:
                self.published_runs.add(run_id)
            self.root = None
            return
        if event.type == "turn.started":
            # Notices belong to the turn that produced them; a new turn starts clean. One about the
            # session's opening stays for its first turn: a message can start both at once.
            self.notices = [{**item, "kind": "opened"} for item in self.notices if item.get("kind") == "opening"]
            self.root = {
                "turn_id": event.turn_id,
                "run_id": str(payload.get("run_id") or ""),
                "started_at": event.emitted_at,
                "prompt": str(payload.get("prompt") or ""),
                "attachments": list(payload.get("attachments") or []),
                "reasoning": "",
                "content": "",
                "tools": {},
                "segment": 0,
                "message_index": payload.get("message_index"),
                "timeline": [_opening_item(event)],
            }
        elif self.root is None:
            if event.type == "usage.request":
                self._usage_request(payload)
            elif event.type == "usage.task":
                self.task_usage = _task_usage(payload)
            return
        elif event.type == "reasoning.delta":
            self.root["reasoning"] += str(payload.get("piece") or "")
        elif event.type == "content.delta":
            self.root["content"] += str(payload.get("piece") or "")
        elif event.type == "content.final":
            self.root["content"] = payload.get("content")
        elif event.type.startswith("tool."):
            _fold_tool(self.root["tools"], event)
        elif event.type == "usage.request":
            self._usage_request(payload)
        elif event.type == "usage.task":
            self.task_usage = _task_usage(payload)

        if self.root is not None:
            self._fold_timeline(event)

    def _fold_aside(self, event_type: str, payload: dict[str, Any]) -> None:
        if event_type == "aside.updated":
            self.asides = [dict(item) for item in payload.get("asides") or ()]
            return
        for item in self.asides:
            if item["id"] == payload.get("id"):
                item["answer"] += str(payload.get("piece") or "")

    def _fold_user_command(self, event_type: str, payload: dict[str, Any]) -> None:
        """The command the person is running. Once it ends, the session's records have it."""
        if event_type == "user_command.started":
            self.user_command = {
                "id": payload.get("id"), "kind": "command", "command": payload.get("command"),
                "status": "running", "output": "",
            }
        elif event_type == "user_command.finished":
            self.user_command = None
        elif self.user_command is not None:
            self.user_command["output"] += str(payload.get("piece") or "")

    def _fold_timeline(self, event: UiEventEnvelope) -> None:
        """Keep active transcript order independently of the bounded replay ring."""
        root = self.root
        assert root is not None
        items = root["timeline"]
        payload = event.payload
        if event.type != "reasoning.delta":
            self._finish_thinking(items, event)
        prefix = root["turn_id"] or event.turn_id or event.event_id
        text_id = f"{prefix}:assistant:{root['segment']}"
        reasoning_id = f"{prefix}:reasoning:{root['segment']}"
        boundary = event.type in {"tool.planned", "tool.awaiting_approval", "tool.running", "turn.interjected"} or (
            event.type == "session.status_changed" and model_turn_started(payload)
        )
        if boundary and any(item["id"] in {text_id, reasoning_id} for item in items):
            root["segment"] += 1
            root["content"] = ""
            root["reasoning"] = ""
        if event.type == "turn.interjected":
            items.append({
                "id": f"{payload.get('command_id') or event.event_id}:interjection",
                "turn_id": event.turn_id, "kind": "text", "role": "user",
                "text": str(payload.get("prompt") or ""), "interjection": True,
            })
        elif event.type in {"reasoning.delta", "content.delta", "content.final"}:
            reasoning = event.type == "reasoning.delta"
            item_id = reasoning_id if reasoning else text_id
            value = str(payload.get("content" if event.type == "content.final" else "piece") or "")
            item = next((item for item in items if item["id"] == item_id), None)
            if item is None:
                if not value:
                    return
                item = {"id": item_id, "turn_id": root["turn_id"],
                        "kind": "reasoning" if reasoning else "text", "role": "assistant", "text": ""}
                if reasoning:
                    item["thinking_since"] = event.emitted_at
                items.append(item)
            item["text"] = value if event.type == "content.final" else item["text"] + value
        elif event.type.startswith("tool."):
            call_id = str(payload.get("call_id") or "")
            if not call_id:
                return
            item = next((item for item in items if item["id"] == call_id), None)
            if item is None:
                item = {"id": call_id, "kind": "tool", "call_id": call_id}
                items.append(item)
            if event.type == "tool.running":
                item.setdefault("running_since", event.emitted_at)
            elif event.type == "tool.finished" and "duration_ms" not in item and "running_since" in item:
                elapsed = _elapsed_ms(item["running_since"], event.emitted_at)
                if elapsed is not None:
                    item["duration_ms"] = elapsed
            tool = root["tools"][call_id]
            for key in ("name", "phase", "arguments", "output"):
                if key in tool:
                    item[key] = deepcopy(tool[key])
            if event.type == "tool.finished":
                item["result"] = deepcopy(public_tool_result(payload))

    @staticmethod
    def _finish_thinking(items: list[dict[str, Any]], event: UiEventEnvelope) -> None:
        """Stamp how long the open thought ran, now that something else arrived."""
        for item in items:
            if "thinking_since" in item and "duration_ms" not in item:
                elapsed = _elapsed_ms(item["thinking_since"], event.emitted_at)
                if elapsed is not None:
                    item["duration_ms"] = elapsed

    def _resolve_interaction(self, event: UiEventEnvelope) -> None:
        """Note a permission answer on its call, or on a line of its own when no call shows it."""
        payload = event.payload
        request_id = str(payload.get("request_id") or "")
        pending = self._pending.pop(request_id, None)
        if pending is None or pending.get("kind") != "permission":
            return
        decision = _permission_decision(str(payload.get("status") or ""), str(payload.get("choice") or ""))
        if decision is None:
            return
        call_id = pending.get("call_id")
        child = pending.get("agent_task_id")
        items = self.root["timeline"] if self.root is not None else []
        if child:
            tools = self.agents.get(str(child), {}).get("tools", {})
            targets = [tools[call_id]] if call_id in tools else []
        else:
            tools = self.root["tools"] if self.root is not None else {}
            targets = [item for item in items if call_id and item.get("call_id") == call_id]
            if call_id in tools:
                tools[call_id]["approval"] = decision
        for target in targets:
            target["approval"] = decision
        if self.root is None or decision == "deny" or (targets and not child):
            return
        items.append({
            "id": request_id, "kind": "approval", "turn_id": event.turn_id,
            "phase": "cancelled" if decision == "abort" else "approved",
            "decision": decision, "interaction": pending,
        })

    def _add_notice(self, event: UiEventEnvelope) -> None:
        code, params = notice_display(event.type, event.payload)
        notice: dict[str, Any] = {
            "id": event.event_id, "type": event.type, "text": notice_text(event.type, event.payload),
        }
        if isinstance(event.payload.get("kind"), str):
            notice["kind"] = event.payload["kind"]
        if code:
            notice.update(code=code, params=params)
        self.notices = [*self.notices, notice][-_MAX_NOTICES:]

    def _usage_request(self, payload: dict[str, Any]) -> None:
        usage = {name: payload.get(name) for name in ("prompt_tokens", "completion_tokens", "total_tokens")}
        # A summary changes the size of the context without a request of its own.
        if self.request_usage is None or any(value is not None for value in usage.values()):
            self.request_usage = usage
        if payload.get("context_tokens") is not None:
            self.context_tokens = payload.get("context_tokens")
        if payload.get("context_limit") is not None:
            self.context_limit = payload.get("context_limit")

    def forget_history(self) -> None:
        """Drop folded state after the session history was rewritten."""
        self.root = None
        self.request_usage = None
        self.context_tokens = None

    def seed(self, turn_ids: set[str], run_ids: set[str]) -> None:
        """Show history that already existed before this process published."""

        if self._seeded:
            return
        self.add_history(turn_ids, run_ids)

    def add_history(self, turn_ids: set[str], run_ids: set[str]) -> None:
        self.published_turns.update(turn_ids)
        self.published_runs.update(run_ids)
        self._seeded = True

    def restore(self, active_turn: dict[str, Any] | None, pending: list[dict[str, Any]]) -> None:
        """Continue from the ``active_turn`` of another fold's ``view`` and its open questions."""
        self.forget_history()
        if active_turn is not None:
            self.root = deepcopy(active_turn)
            self.root["tools"] = {str(tool.get("call_id") or ""): tool for tool in self.root.get("tools") or []}
        self._pending = {str(item.get("request_id") or ""): dict(item) for item in pending}

    def _agent(self, task_id: str, depth: int) -> dict[str, Any]:
        return self.agents.setdefault(task_id, {
            "task_id": task_id,
            "depth": depth,
            "content": "",
            "tools": {},
            "status": "running",
        })

    def _apply_agent_task(self, payload: dict[str, Any]) -> None:
        """Lifecycle of a delegation, reported by the parent that spawned it."""
        task_id = str(payload.get("task_id") or "")
        if not task_id:
            return
        agent = self._agent(task_id, int(payload.get("depth") or 1))
        agent.update({
            "status": str(payload.get("status") or agent["status"]),
            "task": str(payload.get("task") or ""),
            "tool_call_id": str(payload.get("tool_call_id") or ""),
            "steps": payload.get("steps"),
            "step_budget": payload.get("step_budget"),
            "total_tokens": payload.get("usage"),
            "error": str(payload.get("error") or ""),
            "error_code": str(payload.get("error_code") or ""),
            "error_params": dict(payload.get("error_params") or {}),
        })

    def _apply_agent(self, event: UiEventEnvelope, task_id: str, depth: int) -> None:
        agent = self._agent(task_id, depth)
        payload = event.payload
        if event.type == "content.delta":
            agent["content"] += str(payload.get("piece") or "")
        elif event.type == "content.final":
            agent["content"] = payload.get("content")
        elif event.type.startswith("tool."):
            # What it said before a new call belongs above that call, not under everything after it.
            call_id = str(payload.get("call_id") or "")
            said = str(agent["content"] or "").strip()
            if said and call_id not in agent["tools"]:
                agent.setdefault("notes", []).append({"before": call_id, "text": said})
                agent["content"] = ""
            _fold_tool(agent["tools"], event)
        elif event.type == "usage.request":
            agent["request_usage"] = {
                "prompt_tokens": payload.get("prompt_tokens"),
                "completion_tokens": payload.get("completion_tokens"),
                "total_tokens": payload.get("total_tokens"),
            }

    def view(self) -> dict[str, Any]:
        root = None
        if self.root is not None:
            root = deepcopy({**self.root, "tools": list(self.root["tools"].values())})
        agents = []
        for agent in self.agents.values():
            agents.append(deepcopy({**agent, "tools": list(agent["tools"].values())}))
        return {
            "active_turn": root,
            "user_command": deepcopy(self.user_command),
            "agents": agents,
            "notices": deepcopy(self.notices),
            "asides": deepcopy(self.asides),
            "request_usage": self.request_usage,
            "task_usage": self.task_usage,
            "context_tokens": self.context_tokens,
            "context_limit": self.context_limit,
        }


def _task_usage(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        name: payload.get(name)
        for name in (
            "prompt_tokens", "completion_tokens", "total_tokens", "cache_read_tokens",
            "cache_write_tokens", "reasoning_tokens", "cost_usd",
        )
    }


def _drain(target: queue.Queue) -> None:
    while True:
        try:
            target.get_nowait()
        except queue.Empty:
            return


class EventPublisher:
    """Order, retain and fan out one runtime's event stream."""

    def __init__(
        self,
        *,
        project_id: str,
        session_id: str,
        max_events: int = 2_000,
        subscriber_queue_max: int = 256,
    ) -> None:
        if max_events <= 0 or subscriber_queue_max <= 0:
            raise ValueError("event buffers must be positive")
        self.project_id = project_id
        self.session_id = session_id
        self.stream_id = uuid4().hex
        self.max_events = max_events
        self._seq = 0
        self._events: deque[UiEventEnvelope] = deque(maxlen=max_events)
        self._subscribers: dict[str, queue.Queue[UiEventEnvelope]] = {}
        self._listeners: dict[str, Callable[[UiEventEnvelope], None]] = {}
        # Told that what was drawn no longer matches the session, by listener id.
        self._reloads: dict[str, Callable[[], None]] = {}
        self._stale: set[str] = set()
        # Forward the stream to other processes. See ``add_sink``.
        self._sinks: dict[str, Callable[[UiEventEnvelope | None], None]] = {}
        # Whether the events come from another process, which numbers them.
        self._following = False
        self.subscriber_queue_max = subscriber_queue_max
        self.display = DisplayFold()
        self._lock = threading.RLock()
        self._closed = False

    @property
    def latest_seq(self) -> int:
        with self._lock:
            return self._seq

    @property
    def has_notice_viewer(self) -> bool:
        """Internal projections and headless hosts cannot receive a user reminder."""
        with self._lock:
            return not self._closed and (
                any(key not in self._stale and not inbox.full() for key, inbox in self._subscribers.items())
                or any(getattr(listener, "receives_notices", False) is True for listener in self._listeners.values())
                or any(getattr(sink, "receives_notices", False) is True for sink in self._sinks.values())
            )

    def publish(
        self,
        event_type: str,
        payload: dict[str, Any] | None = None,
        *,
        turn_id: str | None = None,
        require_viewer: bool = False,
    ) -> UiEventEnvelope:
        if event_type not in UI_EVENT_TYPES:
            raise ValueError(f"unknown UI event type: {event_type}")
        if event_type == "session.status_changed":
            validate_session_status(payload or {}, self.session_id)
        with self._lock:
            if self._closed:
                raise RuntimeError("event publisher is closed")
            if self._following:
                raise RuntimeError("these events are published by another process")
            if require_viewer and not self.has_notice_viewer:
                raise RuntimeError("no connected notice viewer")
            self._seq += 1
            event = UiEventEnvelope(
                version=UI_EVENT_VERSION,
                stream_id=self.stream_id,
                event_id=uuid4().hex,
                seq=self._seq,
                emitted_at=datetime.now(timezone.utc).isoformat(),
                project_id=self.project_id,
                session_id=self.session_id,
                turn_id=turn_id,
                type=event_type,
                payload=_json_value(payload or {}),
            )
            listeners = self._record(event)
        for listener in listeners:
            listener(event)
        return event

    def _record(self, event: UiEventEnvelope) -> tuple[Callable[[UiEventEnvelope], None], ...]:
        """Keep and fan out one numbered event; returns the listeners to call without the lock."""
        self._events.append(event)
        self.display.apply(event)
        for sink in self._sinks.values():
            sink(event)
        overflow: list[str] = []
        for subscriber_id, target in self._subscribers.items():
            try:
                target.put_nowait(event)
            except queue.Full:
                overflow.append(subscriber_id)
        for subscriber_id in overflow:
            self._stale.add(subscriber_id)
            stale_queue = self._subscribers.get(subscriber_id)
            if stale_queue is not None:
                _drain(stale_queue)
        return tuple(self._listeners.values())

    def add_sink(self, sink: Callable[[UiEventEnvelope | None], None]) -> str:
        """Forward every event from now on, in order, for a copy of this stream.

        The sink runs while the stream is locked: it must only hand the event
        on. It gets None when the history was rewritten and the copy has to
        start over.
        """
        with self._lock:
            sink_id = uuid4().hex
            self._sinks[sink_id] = sink
            return sink_id

    def remove_sink(self, sink_id: str) -> None:
        with self._lock:
            self._sinks.pop(sink_id, None)

    # A copy of a stream that another process publishes

    def follow(
        self, stream_id: str, last_seq: int, *,
        active_turn: dict[str, Any] | None, pending: list[dict[str, Any]],
    ) -> None:
        """Become a copy of that stream from ``last_seq`` on. Whoever shows it loads it again."""
        with self._lock:
            self._following = True
            self.stream_id = stream_id
            self._seq = last_seq
            self._events.clear()
            self.display.restore(active_turn, pending)
        self.reload_viewers()

    def receive(self, event: UiEventEnvelope) -> None:
        """Take one event of the followed stream, keeping its number."""
        with self._lock:
            if self._closed or not self._following:
                return
            self._seq = event.seq
            listeners = self._record(event)
        for listener in listeners:
            listener(event)

    def unfollow(self) -> None:
        """The other process is gone and this one publishes from now on. The stream goes on as it is."""
        with self._lock:
            self._following = False

    @property
    def has_subscribers(self) -> bool:
        with self._lock:
            return bool(self._subscribers)

    @property
    def following(self) -> bool:
        with self._lock:
            return self._following

    def reload_viewers(self, *, redraw: bool = True) -> None:
        """Make everyone who shows this session load it again instead of patching its view.

        Without ``redraw``, listeners, which draw one event after the other, just go on.
        """
        with self._lock:
            for subscriber_id, target in self._subscribers.items():
                self._stale.add(subscriber_id)
                _drain(target)
            for sink in self._sinks.values():
                sink(None)
            reloads = tuple(self._reloads.values()) if redraw else ()
        for reload in reloads:
            reload()

    def capture(self, build: Callable[[int, str], Any]) -> Any:
        """Build a snapshot at the current seq while publish cannot interleave.

        The caller must not do network I/O inside ``build``. The returned
        value's sequence watermark is the seq observed in this critical
        section, not a later read.
        """

        with self._lock:
            return build(self._seq, self.stream_id)

    def history_rewritten(self) -> None:
        """Make every subscriber reload a snapshot instead of patching its view.

        Events already sent describe turns that no longer exist, so the stream
        cannot continue from them.
        """
        with self._lock:
            self.display.forget_history()
        self.reload_viewers()

    def take_stale(self, subscriber_id: str) -> bool:
        """Report and clear a subscriber whose queue overflowed."""

        with self._lock:
            if subscriber_id not in self._stale:
                return False
            self._stale.discard(subscriber_id)
            return True

    def replay(
        self, stream_id: str | None, last_seq: int | None,
    ) -> list[UiEventEnvelope] | None:
        """Return missed events, or None when an authoritative snapshot is needed."""
        with self._lock:
            if stream_id is not None and stream_id != self.stream_id:
                return None
            if last_seq is None:
                return []
            if last_seq < 0 or last_seq > self._seq:
                return None
            if not self._events:
                return [] if last_seq == self._seq else None
            oldest = self._events[0].seq
            if last_seq < oldest - 1:
                return None
            return [event for event in self._events if event.seq > last_seq]

    def subscribe(self) -> tuple[str, queue.Queue[UiEventEnvelope]]:
        subscriber_id = uuid4().hex
        target: queue.Queue[UiEventEnvelope] = queue.Queue(maxsize=self.subscriber_queue_max)
        with self._lock:
            if self._closed:
                raise RuntimeError("event publisher is closed")
            self._subscribers[subscriber_id] = target
        return subscriber_id, target

    def retained_events(self) -> list[UiEventEnvelope]:
        with self._lock:
            return list(self._events)

    def unsubscribe(self, subscriber_id: str) -> None:
        with self._lock:
            self._subscribers.pop(subscriber_id, None)
            self._stale.discard(subscriber_id)

    def add_listener(
        self, listener: Callable[[UiEventEnvelope], None], *, reload: Callable[[], None] | None = None,
    ) -> str:
        """Call ``listener`` with every event, and ``reload`` when it has to start over from the session."""
        listener_id = uuid4().hex
        with self._lock:
            self._listeners[listener_id] = listener
            if reload is not None:
                self._reloads[listener_id] = reload
        return listener_id

    def remove_listener(self, listener_id: str) -> Callable[[UiEventEnvelope], None] | None:
        """Take the listener off. An event being delivered right now may still reach it."""
        with self._lock:
            self._reloads.pop(listener_id, None)
            return self._listeners.pop(listener_id, None)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._sinks.clear()
            self._subscribers.clear()
            self._listeners.clear()
            self._reloads.clear()


def open_session_events(
    session: Session,
    *,
    project_id: str = "local",
    publisher: EventPublisher | None = None,
    scope: EventScope | None = None,
    runtime_resources: RuntimeResources | None = None,
) -> SessionEvents:
    """Open an application event channel. No renderer is required."""
    bus = publisher or EventPublisher(
        project_id=project_id,
        session_id=session.session_id,
    )
    return SessionEvents(bus, runtime_resources=runtime_resources, scope=scope)
