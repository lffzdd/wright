"""Turns in one execution directory, taken across every process of this user."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class DirectoryUser:
    """Work of another process that uses a directory or waits ahead for it."""

    label: str
    pid: int


class DirectoryTicket(ABC):
    @abstractmethod
    def blocked_by(self) -> DirectoryUser | None:
        """Who is ahead, or None once this ticket has the directory."""

    @abstractmethod
    def leave(self) -> None:
        """Give the directory, or the place in the queue, back. Safe to repeat."""


class DirectoryTurns(ABC):
    @abstractmethod
    def enter(self, execution_root: str, label: str) -> DirectoryTicket:
        """Queue behind everyone who came before, in this process or another."""

    @abstractmethod
    def used_elsewhere(self, execution_root: str) -> DirectoryUser | None:
        """The first user from another process, if any."""


__all__ = ["DirectoryTicket", "DirectoryTurns", "DirectoryUser"]
