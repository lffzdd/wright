"""Dispatch lifecycle events to a trace and optional matched hooks."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from ...core.logger import get_logger
from ...domain.model.lifecycle import (
    BLOCKING_EVENTS,
    HookDecision,
    HookLater,
    HookRegistration,
    LifecycleEvent,
    LifecycleEventName,
    TraceSink,
    _join_context,
)

logger = get_logger(__name__)


@dataclass(frozen=True)
class HookFeedback:
    """What hooks left for an agent's next model request."""

    context: str = ""
    # Set when a hook ended the turn.
    stop: str | None = None


class LifecycleManager:
    """Dispatch lifecycle events to a trace and optional matched hooks."""

    def __init__(self, session_id: str, recorder: TraceSink | None = None) -> None:
        self.session_id = session_id
        self.recorder = recorder
        self._hooks: dict[str, list[HookRegistration]] = {}
        # The hooks file as this session read it when it opened; later edits do not reach it.
        self.loaded_hooks: tuple[Any, ...] = ()
        # Shows the person what a hook says to them, and starts a turn for a hook that asks for one.
        self.on_notice: Callable[[str], None] | None = None
        self.on_wake: Callable[[], None] | None = None
        self._sequence = recorder.last_sequence() if recorder is not None else 0
        self._lock = threading.RLock()
        # By agent; the session's own is ``None``.
        self._context: dict[str | None, list[str]] = {}
        self._stops: dict[str | None, str] = {}
        self._awaited: list[threading.Thread] = []
        self._closed = threading.Event()
        self._cleanups: list[Callable[[], None]] = []

    def register(self, *registrations: HookRegistration) -> None:
        with self._lock:
            for registration in registrations:
                self._hooks.setdefault(registration.event, []).append(registration)

    def unregister(self, *registrations: HookRegistration) -> None:
        with self._lock:
            for registration in registrations:
                self._hooks[registration.event].remove(registration)

    @property
    def has_hooks(self) -> bool:
        with self._lock:
            return any(self._hooks.values())

    def is_closed(self) -> bool:
        return self._closed.is_set()

    def when_closed(self, cleanup: Callable[[], None]) -> None:
        self._cleanups.append(cleanup)

    def close(self) -> None:
        """The session ends; hooks that still run beside it are stopped."""
        self._closed.set()
        for cleanup in self._cleanups:
            try:
                cleanup()
            except OSError:
                logger.debug("hook cleanup failed", exc_info=True)

    def has_context(self, agent_task_id: str | None = None) -> bool:
        with self._lock:
            return bool(self._context.get(agent_task_id))

    def take_feedback(self, agent_task_id: str | None = None, cancelled: Callable[[], bool] = lambda: False) -> HookFeedback:
        """What hooks said since the last request. Waits for those the request depends on."""
        while not cancelled():
            with self._lock:
                self._awaited = [thread for thread in self._awaited if thread.is_alive()]
                waiting = self._awaited[0] if self._awaited else None
            if waiting is None:
                break
            waiting.join(0.1)
        with self._lock:
            return HookFeedback("\n\n".join(self._context.pop(agent_task_id, ())), self._stops.pop(agent_task_id, None))

    def emit(
        self,
        event: LifecycleEventName,
        payload: Mapping[str, Any] | None = None,
        *,
        agent_task_id: str | None = None,
        root_turn_id: str = "",
        only: Sequence[HookRegistration] | None = None,
    ) -> HookDecision:
        """Record the event and run its hooks, or just ``only`` these."""
        current_payload = dict(payload or {})
        with self._lock:
            lifecycle_event = self._new_event(
                event,
                current_payload,
                agent_task_id=agent_task_id,
                root_turn_id=root_turn_id,
            )
            self._record(lifecycle_event)
            hooks = [hook for hook in self._hooks.get(event, ()) if only is None or hook in only]

        aggregate = HookDecision()
        for registration in hooks:
            if not registration.matches(current_payload):
                continue
            if registration.run != "inline":
                self._start(registration, lifecycle_event)
                continue
            decision, error = self._call(registration, lifecycle_event)
            if decision is None:
                if event == "pre_tool_use" and registration.fail_closed:
                    return replace(aggregate, decision="deny", reason=f"hook {registration.name} failed: {error}")
                continue
            if decision.updated_input is not None:
                current_payload["arguments"] = dict(decision.updated_input)
            aggregate = _combined(aggregate, decision)
            if event != "user_prompt_submit":  # The runner adds that one to the message itself.
                self._keep_context(agent_task_id, decision.additional_context)
            if decision.stop and event != "user_prompt_submit":
                if event not in {"agent_stop", "subagent_stop"}:  # There the turn ends anyway.
                    with self._lock:
                        self._stops[agent_task_id] = decision.reason
                return aggregate
            if decision.decision == "deny" and event in BLOCKING_EVENTS:
                return replace(aggregate, decision="deny", reason=decision.reason or f"blocked by hook {registration.name}")
        return aggregate

    def _call(self, registration: HookRegistration, event: LifecycleEvent) -> tuple[HookDecision | None, Exception | None]:
        started = time.monotonic()
        try:
            answer = registration.callback(event)
            if isinstance(answer, HookLater):
                finish = answer.finish
                self._start(replace(registration, callback=lambda _event: finish(), run="background"), event)
                return HookDecision(), None
            decision = HookDecision.from_value(answer)
        except Exception as exc:  # 已记入 hook_error；只有工具闸门失败时拒绝，其余 fail-open
            self._record_hook_error(event, registration, exc, _elapsed_ms(started))
            return None, exc
        self._record_hook_result(event, registration.name, decision, _elapsed_ms(started))
        if decision.notice and self.on_notice is not None:
            self.on_notice(f"{registration.name}: {decision.notice}")
        return decision, None

    def _start(self, registration: HookRegistration, event: LifecycleEvent) -> None:
        def work() -> None:
            decision, _error = self._call(registration, event)
            if decision is None or self._closed.is_set() or not decision.additional_context:
                return
            self._keep_context(event.agent_task_id, decision.additional_context)
            if registration.run == "wake" and decision.decision == "deny" and event.agent_task_id is None and self.on_wake is not None:
                self.on_wake()

        thread = threading.Thread(target=work, name=f"hook-{registration.name}", daemon=True)
        if registration.run == "wait":
            with self._lock:
                self._awaited.append(thread)
        thread.start()

    def _keep_context(self, agent_task_id: str | None, text: str) -> None:
        if text:
            with self._lock:
                self._context.setdefault(agent_task_id, []).append(text)

    def _new_event(
        self,
        event: LifecycleEventName,
        payload: dict[str, Any],
        *,
        agent_task_id: str | None,
        root_turn_id: str,
    ) -> LifecycleEvent:
        with self._lock:
            self._sequence += 1
            sequence = self._sequence
        return LifecycleEvent(
            event=event,
            session_id=self.session_id,
            sequence=sequence,
            timestamp=time.time(),
            payload=payload,
            agent_task_id=agent_task_id,
            root_turn_id=root_turn_id,
        )

    def _record(self, event: LifecycleEvent) -> None:
        if self.recorder is not None:
            self.recorder.append(event)

    def _record_hook_error(
        self,
        source: LifecycleEvent,
        registration: HookRegistration,
        error: Exception,
        duration_ms: int,
    ) -> None:
        with self._lock:
            event = self._new_event(
                "hook_error",
                {
                    "source_event": source.event,
                    "source_event_id": source.event_id,
                    "hook": registration.name,
                    "error": f"{type(error).__name__}: {error}"[:2_000],
                    "blocked": source.event == "pre_tool_use" and registration.fail_closed,
                    "duration_ms": duration_ms,
                },
                agent_task_id=source.agent_task_id,
                root_turn_id=source.root_turn_id,
            )
            self._record(event)

    def _record_hook_result(
        self,
        source: LifecycleEvent,
        hook_name: str,
        decision: HookDecision,
        duration_ms: int,
    ) -> None:
        with self._lock:
            event = self._new_event(
                "hook_result",
                {
                    "source_event": source.event,
                    "source_event_id": source.event_id,
                    "hook": hook_name,
                    "decision": decision.decision,
                    "reason": decision.reason,
                    "updated_input": decision.updated_input,
                    "additional_context": decision.additional_context,
                    **({"permission": decision.permission} if decision.permission else {}),
                    **({"notice": decision.notice} if decision.notice else {}),
                    **({"stop": True} if decision.stop else {}),
                    "duration_ms": duration_ms,
                },
                agent_task_id=source.agent_task_id,
                root_turn_id=source.root_turn_id,
            )
            self._record(event)


def _elapsed_ms(started: float) -> int:
    return round((time.monotonic() - started) * 1000)


def _combined(earlier: HookDecision, later: HookDecision) -> HookDecision:
    """Several hooks of one event. Asking the person wins over answering for them."""
    asks = "ask" in (earlier.permission, later.permission)
    return HookDecision(
        reason=later.reason if (later.permission and later.permission != earlier.permission) or later.stop else earlier.reason,
        updated_input=dict(later.updated_input) if later.updated_input is not None else earlier.updated_input,
        additional_context=_join_context(earlier.additional_context, later.additional_context),
        permission="ask" if asks else later.permission or earlier.permission,
        stop=later.stop,
    )
