"""Serialize top-level work that shares one execution directory.

Interactive turns, durable automations, background commands, and subagents
use one queue per resolved execution root. A child of work that already holds
the directory inherits that occupancy immediately. Waiting releases this
module's lock, so another session can still be queried or cancelled.

With ``DirectoryTurns`` the same first-come order spans every Wright process:
each piece of top-level work also takes a ticket there, and starts once it is
first in line both here and there.
"""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable
from contextvars import ContextVar, Token
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from ...core.logger import get_logger
from ...domain.gateway.directory_turns import (
    DirectoryTicket,
    DirectoryTurns,
)

logger = get_logger(__name__)

# How often work that waits for another process looks again.
_TURN_POLL_SECONDS = 0.1


class DirectoryWaitCancelled(RuntimeError):
    """The waiter left the queue. The current holder is unchanged."""

    def __init__(self, holder_id: str) -> None:
        self.holder_id = holder_id
        super().__init__(f"directory wait cancelled: {holder_id}")


@dataclass
class DirectoryLease:
    """One live occupancy of an execution directory."""

    lease_id: str
    execution_root: str
    kind: str
    holder_id: str
    session_id: str
    parent_lease_id: str | None
    label: str

    def release(self) -> None:
        release = getattr(self, "_release", None)
        if release is not None:
            release(self.lease_id)


@dataclass(frozen=True)
class DirectoryBinding:
    coordinator: DirectoryExecutionCoordinator
    lease: DirectoryLease


_binding: ContextVar[DirectoryBinding | None] = ContextVar(
    "wright_directory_binding", default=None
)


def current_directory_binding() -> DirectoryBinding | None:
    return _binding.get()


def bind_directory_work(coordinator: DirectoryExecutionCoordinator, lease: DirectoryLease) -> Token:
    return _binding.set(DirectoryBinding(coordinator, lease))


def reset_directory_work(token: Token) -> None:
    _binding.reset(token)


class WaitReason(str):
    """Why work waits for its directory, in English, with the code interfaces translate it by."""

    code: str
    name: str
    pid: str

    def __new__(cls, text: str, code: str, *, name: str = "", pid: int | None = None) -> WaitReason:
        reason = super().__new__(cls, text)
        reason.code, reason.name, reason.pid = code, name, "" if pid is None else str(pid)
        return reason

    @classmethod
    def for_user(cls, label: str, pid: int | None = None) -> WaitReason:
        """``label`` names a session or a scheduled run; ``pid`` is given when another process has it."""
        kind, _, name = label.rpartition(" ")
        code = "queue.automation" if kind == "automation run" else "queue.session"
        if pid is None:
            return cls(f"waiting for {label} to finish in this directory", code, name=name)
        return cls(
            f"waiting for {label} in another Wright (process {pid}) to finish in this directory",
            f"{code}_elsewhere", name=name, pid=pid,
        )


def wait_fields(reason: str | None) -> dict[str, str]:
    """A reason as the fields of a status event or a session summary."""
    if not isinstance(reason, WaitReason):
        return {"queue_reason": reason or ""}
    return {
        "queue_reason": str(reason), "queue_code": reason.code, "queue_name": reason.name, "queue_pid": reason.pid,
    }


_ANY_DIRECTORY_WORK = WaitReason("waiting for the execution directory", "queue.directory")


@dataclass
class _Waiter:
    holder_id: str
    session_id: str
    kind: str
    label: str
    ready: threading.Event
    lease: DirectoryLease | None = None
    cancelled: bool = False
    reason: WaitReason = _ANY_DIRECTORY_WORK
    ticket: DirectoryTicket | None = None


class DirectoryExecutionCoordinator:
    """FIFO directory leases. The lock is never held while a waiter sleeps."""

    def __init__(self, turns: DirectoryTurns | None = None) -> None:
        self._turns = turns
        # The ticket of the work that holds each directory, until its last lease is released.
        self._tickets: dict[str, DirectoryTicket] = {}
        # Local queue heads reserve a place before the cross-process ticket is ready.
        self._admitted: set[str] = set()
        self._lock = threading.RLock()
        self._holders: dict[str, dict[str, DirectoryLease]] = {}
        self._queues: dict[str, deque[_Waiter]] = {}
        self._by_id: dict[str, DirectoryLease] = {}
        self._waiters: dict[tuple[str, str], _Waiter] = {}

    def acquire(
        self,
        execution_root: Path | str,
        *,
        kind: str,
        holder_id: str,
        session_id: str,
        label: str,
        parent_lease_id: str | None = None,
        cancel: threading.Event | None = None,
        on_queued: Callable[[str], None] | None = None,
    ) -> DirectoryLease:
        root = _normalize(execution_root)
        with self._lock:
            inherited = self._inherited_locked(root, parent_lease_id)
            if inherited is not None:
                return self._grant_locked(
                    root, kind=kind, holder_id=holder_id, session_id=session_id,
                    parent_lease_id=parent_lease_id, label=label,
                )
            free = self._can_grant_locked(root)
            if not free and cancel is not None and cancel.is_set():
                raise DirectoryWaitCancelled(holder_id)
            # Under this lock, so that the order here is also the order of the tickets.
            ticket = self._turns.enter(root, label) if self._turns is not None else None
            if free:
                lease = self._grant_locked(
                    root, kind=kind, holder_id=holder_id, session_id=session_id,
                    parent_lease_id=None, label=label,
                )
                if ticket is None:
                    self._admitted.add(root)
                    return lease
                self._tickets[root] = ticket
            else:
                waiter = _Waiter(
                    holder_id=holder_id, session_id=session_id, kind=kind, label=label,
                    ready=threading.Event(), reason=self._reason_locked(root), ticket=ticket,
                )
                self._queues.setdefault(root, deque()).append(waiter)
                self._waiters[(session_id, holder_id)] = waiter
                reason = waiter.reason
        if not free:
            try:
                if on_queued is not None:
                    on_queued(reason)
                lease = self._wait_here(root, waiter, cancel)
            except BaseException:
                self._drop_waiter(root, waiter)
                raise
        return self._wait_elsewhere(root, lease, ticket, cancel, on_queued)

    def _wait_elsewhere(
        self,
        root: str,
        lease: DirectoryLease,
        ticket: DirectoryTicket | None,
        cancel: threading.Event | None,
        on_queued: Callable[[str], None] | None,
    ) -> DirectoryLease:
        """This process's turn has come here; wait until it has among all processes too."""
        if ticket is None:
            return lease
        waiter: _Waiter | None = None
        try:
            while (user := ticket.blocked_by()) is not None:
                if cancel is not None and cancel.is_set():
                    raise DirectoryWaitCancelled(lease.holder_id)
                reason = WaitReason.for_user(user.label, user.pid)
                if waiter is None or waiter.reason != reason:
                    with self._lock:
                        waiter = waiter or _Waiter(
                            holder_id=lease.holder_id, session_id=lease.session_id, kind=lease.kind,
                            label=lease.label, ready=threading.Event(),
                        )
                        waiter.reason = reason
                        self._waiters[(lease.session_id, lease.holder_id)] = waiter
                    if on_queued is not None:
                        on_queued(reason)
                if waiter.ready.wait(_TURN_POLL_SECONDS):  # only cancel_waiters sets it
                    raise DirectoryWaitCancelled(lease.holder_id)
            with self._lock:
                if waiter is not None and (waiter.cancelled or (cancel is not None and cancel.is_set())):
                    raise DirectoryWaitCancelled(lease.holder_id)
                self._admitted.add(root)
            return lease
        except BaseException:
            self.release(lease.lease_id)
            raise
        finally:
            if waiter is not None:
                with self._lock:
                    self._waiters.pop((lease.session_id, lease.holder_id), None)

    def _wait_here(self, root: str, waiter: _Waiter, cancel: threading.Event | None) -> DirectoryLease:
        holder_id, session_id = waiter.holder_id, waiter.session_id
        while not waiter.ready.wait(timeout=0.05):
            if cancel is not None and cancel.is_set():
                raise DirectoryWaitCancelled(holder_id)
        with self._lock:
            self._waiters.pop((session_id, holder_id), None)
            if waiter.cancelled or waiter.lease is None or (cancel is not None and cancel.is_set()):
                raise DirectoryWaitCancelled(holder_id)
            if waiter.ticket is None:
                self._admitted.add(root)
            return waiter.lease

    def retain(
        self,
        parent_lease_id: str,
        *,
        kind: str,
        holder_id: str,
        session_id: str,
        label: str,
    ) -> DirectoryLease:
        """Keep the directory occupied after the parent lease is released.

        This does not enter the queue and cannot deadlock a parent that is
        waiting for the child: the parent already holds the directory.
        """

        with self._lock:
            parent = self._by_id.get(parent_lease_id)
            if parent is None or parent.execution_root not in self._admitted:
                raise RuntimeError("parent directory lease is no longer held")
            return self._grant_locked(
                parent.execution_root, kind=kind, holder_id=holder_id,
                session_id=session_id, parent_lease_id=parent_lease_id, label=label,
            )

    def join(
        self, execution_root: Path | str, *, beside: str, kind: str, holder_id: str, session_id: str, label: str,
        cancel: threading.Event | None = None,
    ) -> DirectoryLease:
        """Work in a directory together with the session ``beside`` while that one has it, or in line like anyone."""
        root = _normalize(execution_root)
        with self._lock:
            held = next((lease for lease in self._holders.get(root, {}).values() if lease.session_id == beside), None)
            if held is not None and root in self._admitted:
                return self._grant_locked(
                    root, kind=kind, holder_id=holder_id, session_id=session_id, parent_lease_id=held.lease_id, label=label,
                )
        return self.acquire(root, kind=kind, holder_id=holder_id, session_id=session_id, label=label, cancel=cancel)

    def release(self, lease_id: str) -> None:
        grant: tuple[_Waiter, DirectoryLease] | None = None
        with self._lock:
            lease = self._by_id.pop(lease_id, None)
            if lease is None:
                return
            holders = self._holders.get(lease.execution_root)
            if holders is not None:
                holders.pop(lease_id, None)
                if not holders:
                    self._holders.pop(lease.execution_root, None)
            if self._holders.get(lease.execution_root):
                return
            self._admitted.discard(lease.execution_root)
            _leave(self._tickets.pop(lease.execution_root, None))
            queue = self._queues.get(lease.execution_root)
            if not queue:
                self._queues.pop(lease.execution_root, None)
                return
            waiter = queue.popleft()
            while waiter.cancelled:
                if not queue:
                    self._queues.pop(lease.execution_root, None)
                    return
                waiter = queue.popleft()
            if not queue:
                self._queues.pop(lease.execution_root, None)
            granted = self._grant_locked(
                lease.execution_root, kind=waiter.kind, holder_id=waiter.holder_id,
                session_id=waiter.session_id, parent_lease_id=None, label=waiter.label,
            )
            waiter.lease = granted
            if waiter.ticket is not None:
                self._tickets[lease.execution_root] = waiter.ticket
            grant = (waiter, granted)
        if grant is not None:
            grant[0].ready.set()

    def cancel_waiters(
        self, *, session_id: str | None = None, holder_id: str | None = None,
    ) -> int:
        """Remove queued waiters. Holders keep running."""

        cancelled = 0
        with self._lock:
            for root, queue in list(self._queues.items()):
                kept: deque[_Waiter] = deque()
                for waiter in queue:
                    matched = (
                        (session_id is None or waiter.session_id == session_id)
                        and (holder_id is None or waiter.holder_id == holder_id)
                    )
                    if matched:
                        waiter.cancelled = True
                        waiter.ready.set()
                        _leave(waiter.ticket)
                        self._waiters.pop((waiter.session_id, waiter.holder_id), None)
                        cancelled += 1
                    else:
                        kept.append(waiter)
                if kept:
                    self._queues[root] = kept
                else:
                    self._queues.pop(root, None)
            # Work that is first here but waits for another process.
            for key, waiter in list(self._waiters.items()):
                if (session_id is None or waiter.session_id == session_id) and (
                    holder_id is None or waiter.holder_id == holder_id
                ):
                    waiter.cancelled = True
                    waiter.ready.set()
                    self._waiters.pop(key, None)
                    cancelled += 1
        return cancelled

    def occupied(self, execution_root: Path | str) -> bool:
        """Whether anything works in the directory, in this process or another."""
        root = _normalize(execution_root)
        with self._lock:
            if self._holders.get(root):
                return True
        return self._turns is not None and self._turns.used_elsewhere(root) is not None

    def waiting_reason(self, session_id: str) -> WaitReason | None:
        with self._lock:
            for waiter in self._waiters.values():
                if waiter.session_id == session_id and not waiter.cancelled:
                    return waiter.reason
        return None

    def describe(self, execution_root: Path | str) -> dict[str, object]:
        root = _normalize(execution_root)
        with self._lock:
            holders = [
                {
                    "lease_id": lease.lease_id,
                    "kind": lease.kind,
                    "holder_id": lease.holder_id,
                    "session_id": lease.session_id,
                    "label": lease.label,
                }
                for lease in self._holders.get(root, {}).values()
            ]
            queue = [
                {
                    "position": index,
                    "kind": waiter.kind,
                    "holder_id": waiter.holder_id,
                    "session_id": waiter.session_id,
                    "label": waiter.label,
                    "reason": waiter.reason,
                }
                for index, waiter in enumerate(self._queues.get(root, ()), start=1)
            ]
        return {"execution_root": root, "holders": holders, "queue": queue}

    def _drop_waiter(self, root: str, waiter: _Waiter) -> None:
        granted: DirectoryLease | None = None
        with self._lock:
            queue = self._queues.get(root)
            if queue is not None:
                kept = deque(item for item in queue if item is not waiter)
                if kept:
                    self._queues[root] = kept
                else:
                    self._queues.pop(root, None)
            granted, waiter.lease = waiter.lease, None
            if granted is None:
                _leave(waiter.ticket)
            waiter.cancelled = True
            self._waiters.pop((waiter.session_id, waiter.holder_id), None)
        if granted is not None:  # its turn came at the same moment
            self.release(granted.lease_id)

    def _inherited_locked(self, root: str, parent_lease_id: str | None) -> DirectoryLease | None:
        if not parent_lease_id:
            return None
        parent = self._by_id.get(parent_lease_id)
        if parent is None or parent.execution_root != root or root not in self._admitted:
            return None
        return parent

    def _can_grant_locked(self, root: str) -> bool:
        return not self._holders.get(root) and not self._queues.get(root)

    def _reason_locked(self, root: str) -> WaitReason:
        holders = list(self._holders.get(root, {}).values())
        if not holders:
            waiting = self._queues.get(root)
            if waiting:
                return WaitReason.for_user(waiting[0].label)
            return _ANY_DIRECTORY_WORK
        return WaitReason.for_user(holders[0].label)

    def _grant_locked(
        self,
        root: str,
        *,
        kind: str,
        holder_id: str,
        session_id: str,
        parent_lease_id: str | None,
        label: str,
    ) -> DirectoryLease:
        lease = DirectoryLease(
            lease_id=uuid4().hex,
            execution_root=root,
            kind=kind,
            holder_id=holder_id,
            session_id=session_id,
            parent_lease_id=parent_lease_id,
            label=label,
        )
        lease._release = self.release  # type: ignore[attr-defined]
        self._by_id[lease.lease_id] = lease
        self._holders.setdefault(root, {})[lease.lease_id] = lease
        return lease


def _leave(ticket: DirectoryTicket | None) -> None:
    if ticket is None:
        return
    try:
        ticket.leave()
    except OSError:
        # The place is given up when this process exits; the work itself is done.
        logger.warning("could not leave the queue of an execution directory", exc_info=True)


def _normalize(execution_root: Path | str) -> str:
    return str(Path(execution_root).expanduser().resolve())


__all__ = [
    "DirectoryBinding",
    "DirectoryExecutionCoordinator",
    "DirectoryLease",
    "DirectoryWaitCancelled",
    "WaitReason",
    "bind_directory_work",
    "current_directory_binding",
    "reset_directory_work",
    "wait_fields",
]
