"""What a phone is told about while its page is closed: an agent that waits for an answer, and one that is done."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from ..background.sessions import RunningSession, running_sessions
from ..i18n import t


class PhoneNotices:
    def __init__(self, sessions: Callable[[], Iterable[RunningSession]] = running_sessions) -> None:
        self._sessions = sessions
        self._states: dict[str, str] | None = None
        self._titles: dict[str, str] = {}
        self._said: set[str] = set()

    def look(self) -> list[dict[str, Any]]:
        """What happened since the last look. A question is told of at the second look: at the computer it is often answered at once."""
        before, now = self._states, {}
        for session in self._sessions():
            identity = session.owner.session_id
            now[identity] = session.state if session.state != "unknown" else (before or {}).get(identity, "unknown")
            if session.title:
                self._titles[identity] = session.title
        self._states = now
        self._said &= {identity for identity, state in now.items() if state == "waiting"}
        if before is None:
            return []
        told = []
        for identity, state in before.items():
            # A process that only finished this work is gone when it is done.
            current = now.get(identity, "idle")
            if state in {"working", "waiting"} and current == "idle":
                told.append(self._message(identity, "done"))
            elif state == current == "waiting" and identity not in self._said:
                self._said.add(identity)
                told.append(self._message(identity, "waiting"))
        return told

    def _message(self, identity: str, kind: str) -> dict[str, Any]:
        title = self._titles.get(identity) or "Wright"
        return {"title": title[:80], "body": t(f"remote.notice.{kind}"), "session": identity}


__all__ = ["PhoneNotices"]
