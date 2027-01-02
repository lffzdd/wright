"""Adapters between the shared interaction mailbox and a host.

``InteractionBroker`` publishes each request to everyone who follows the
session. ``InteractionHub`` also wakes the one terminal collector. Neither
owns a second state machine.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from ..application.session.mailbox import (
    InteractionKind,
    InteractionMailbox,
    InteractionRequest,
    ResolutionWriter,
    decision_record,
)

if TYPE_CHECKING:
    from ..application.session_runtime.publisher import EventPublisher

# prompt_toolkit Application.exit(result=...) 用来打断正在进行的主输入。
PROMPT_INTERRUPTED = object()


class InteractionBroker:
    """The mailbox blocks the asker, and this object publishes each request and its end.

    Everyone who follows the session sees the request, also in other processes,
    and whoever answers first decides it.
    """

    def __init__(self, publisher: EventPublisher | None = None) -> None:
        self.publisher = publisher
        self._mailbox = InteractionMailbox(delivers=True)

    def set_persistence(
        self,
        on_requested: Callable[[str, InteractionKind, dict[str, Any]], None],
        on_resolved: ResolutionWriter,
    ) -> None:
        self._mailbox.set_persistence(on_requested, on_resolved)

    def request(self, kind: InteractionKind, payload: dict[str, Any], *, validator=None, cancelled=None) -> Any:
        def announce(request: InteractionRequest) -> None:
            self._publish("interaction.requested", {**payload, "request_id": request.request_id, "kind": kind})

        item = self._mailbox.begin(kind, payload, announce=announce)
        if item is None:
            return "deny" if kind == "permission" else None
        if not item.done.is_set():
            try:
                self._arrived()
            except Exception:
                self._mailbox.cancel(item.request_id, before_wake=self._publish_cancelled)
                raise
        return self._mailbox.wait(
            item, validator=validator, resolve=self.resolve, cancelled=cancelled,
            cancel=lambda request_id: self._mailbox.cancel(request_id, before_wake=self._publish_cancelled),
        )

    def resolve(self, request_id: str, answer: Any) -> bool:
        pending = {
            entry["request_id"]: entry for entry in self._mailbox.snapshot()
        }
        current = pending.get(request_id, {})
        kind = str(current.get("kind") or "permission")
        resolved = self._mailbox.resolve(request_id, answer, on_stale=self._publish_cancelled)
        if not resolved:
            return False
        record = decision_record(kind, answer, current)  # type: ignore[arg-type]
        self._publish(
            "interaction.resolved",
            {"request_id": request_id, "kind": kind, "status": record["status"], "choice": record["choice"]},
        )
        return True

    def mirror(self, request_id: str, kind: InteractionKind, payload: dict[str, Any]) -> None:
        """Show a request that waits in the process running this session."""
        if self._mailbox.mirror(request_id, kind, payload):
            self._arrived()

    def withdraw(self, request_id: str | None = None) -> None:
        """Take back this mirrored request, or all of them."""
        self._mailbox.withdraw(request_id)

    def snapshot(self) -> list[dict[str, Any]]:
        return self._mailbox.snapshot()

    def has_pending(self) -> bool:
        return self._mailbox.has_pending()

    @property
    def closed(self) -> bool:
        return self._mailbox.closed

    def close(self) -> None:
        self._mailbox.withdraw()
        self._mailbox.close(before_wake=self._publish_cancelled)

    def cancel_pending(self) -> None:
        self._mailbox.cancel_pending(before_wake=self._publish_cancelled)

    def _arrived(self) -> None:
        """A request can be collected now."""

    def _publish(self, event_type: str, payload: dict[str, Any]) -> None:
        if self.publisher is not None:
            self.publisher.publish(event_type, payload)

    def _publish_cancelled(self, item: InteractionRequest) -> None:
        self._publish(
            "interaction.resolved",
            {
                "request_id": item.request_id,
                "kind": item.kind,
                "status": "cancelled",
                "cancelled": True,
            },
        )


class InteractionHub(InteractionBroker):
    """Terminal adapter: poll on the collector thread, interrupt its prompt.

    The session directory sets ``publisher`` when the session opens.
    """

    def __init__(self) -> None:
        super().__init__()
        self._collector_ident: int | None = None
        self._interrupt: Callable[[], None] | None = None

    def bind_collector(self, interrupt: Callable[[], None] | None = None) -> None:
        """在唯一读 stdin 的线程里调用一次。"""
        self._collector_ident = threading.get_ident()
        self._interrupt = interrupt

    def is_collector_thread(self) -> bool:
        return (
            self._collector_ident is not None
            and threading.get_ident() == self._collector_ident
        )

    def poll(self) -> InteractionRequest | None:
        return self._mailbox.poll()

    def _arrived(self) -> None:
        interrupt = self._interrupt
        if interrupt is not None:
            interrupt()

    def wait_for_idle_or_request(self, idle: threading.Event) -> None:
        """Agent 忙碌时不画主输入框，但仍能被权限请求唤醒。"""
        while not idle.is_set() and not self.has_pending():
            idle.wait(timeout=0.1)


__all__ = [
    "PROMPT_INTERRUPTED",
    "InteractionBroker",
    "InteractionHub",
    "InteractionKind",
    "InteractionRequest",
    "decision_record",
]
