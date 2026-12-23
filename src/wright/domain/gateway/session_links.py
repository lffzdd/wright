"""Who runs a session on this machine, and how another Wright process reaches it.

One process owns a session while it is open. Ownership is an operating system
lock, so it ends with the process however the process ends. The owner also
publishes where it can be reached, and other processes of the same user connect
there instead of opening the checkpoint a second time.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

# Raise this when a message changes its meaning. Both ends compare it first.
LINK_PROTOCOL = 1


class LinkError(RuntimeError):
    """The other process cannot be reached, or the connection ended."""


class LinkRefused(LinkError):
    """The other end answered and declined; the message says why."""


class SessionOwnedError(RuntimeError):
    """Another opening of this session, here or in another process, holds it."""

    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        super().__init__(f"session {session_id} is already open")


@dataclass(frozen=True)
class SessionOwner:
    """What an owner tells other processes of the same user about itself."""

    session_id: str
    pid: int
    interface: str
    execution_root: str
    address: str
    # Only a process that can read this record may connect: a sandboxed command
    # may reach local sockets, but not the directory the record is in.
    token: str = field(repr=False)
    protocol: int = LINK_PROTOCOL
    version: str = ""
    started_at: str = ""
    # Whether the schedules of this session should run while it is open.
    automation: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> SessionOwner:
        return cls(
            session_id=str(value["session_id"]), pid=int(value["pid"]), interface=str(value.get("interface") or ""),
            execution_root=str(value.get("execution_root") or ""), address=str(value.get("address") or ""),
            token=str(value.get("token") or ""), protocol=int(value.get("protocol") or 0),
            version=str(value.get("version") or ""), started_at=str(value.get("started_at") or ""),
            automation=bool(value.get("automation", True)),
        )


class Channel(ABC):
    """A message connection to a process of the same user on this machine."""

    @abstractmethod
    def send(self, message: dict[str, Any]) -> None:
        """Send one message whole. Raises ``LinkError`` when the connection has ended."""

    @abstractmethod
    def receive(self, timeout: float | None = None) -> dict[str, Any]:
        """The next message. Raises ``LinkError`` at the end, or when ``timeout`` seconds pass."""

    @abstractmethod
    def close(self) -> None:
        """End the connection and wake a blocked ``receive``. Safe to repeat."""


class ChannelListener(ABC):
    address: str

    @abstractmethod
    def serve(self, on_channel: Callable[[Channel], None]) -> None:
        """Hand over each accepted connection until ``close``. Blocks its thread."""

    @abstractmethod
    def close(self) -> None: ...


class SessionClaim(ABC):
    """Sole ownership of one session, held until ``release``."""

    session_id: str

    @abstractmethod
    def publish(self, owner: SessionOwner) -> None:
        """Tell other processes where this session can be reached."""

    @abstractmethod
    def release(self) -> None: ...


class SessionLinks(ABC):
    """Ownership of the sessions of one project."""

    @abstractmethod
    def claim(self, session_id: str) -> SessionClaim:
        """Own a session. Raises ``SessionOwnedError`` when someone else does."""

    @abstractmethod
    def owner(self, session_id: str) -> SessionOwner | None:
        """The live owner, or None when nobody has it open or it has not said where it is yet."""

    @abstractmethod
    def owners(self) -> list[SessionOwner]:
        """Every live owner of a session of this project, this process included."""

    @abstractmethod
    def listen(self) -> ChannelListener: ...

    @abstractmethod
    def connect(self, owner: SessionOwner, *, timeout: float) -> Channel:
        """A connection to ``owner``. Raises ``LinkError`` when it cannot be reached."""


__all__ = [
    "LINK_PROTOCOL",
    "Channel",
    "ChannelListener",
    "LinkError",
    "LinkRefused",
    "SessionClaim",
    "SessionLinks",
    "SessionOwnedError",
    "SessionOwner",
]
