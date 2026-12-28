"""The sessions that run on this machine, in whichever process."""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...application.composition.stores import project_session_links
from ...application.session.directory import SessionDirectory
from ...application.session.sharing import ask_summary
from ...application.workspace.catalog import WorkspaceCatalog
from ...core.background_hosts import HostRecord, live_hosts
from ...domain.gateway.session_links import LinkError, SessionOwner
from ...domain.model.session.side import is_side_session
from ..session_operations import session_operations
from .resident import stop_host

_ANSWER_SECONDS = 2.0


@dataclass(frozen=True)
class RunningSession:
    owner: SessionOwner
    project_root: Path
    # The process without a terminal that runs it, if it is one.
    host: HostRecord | None
    # ``working``, ``waiting`` for an answer, ``queued`` behind another one, ``idle``, or ``unknown``.
    state: str
    title: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.owner.session_id, "state": self.state, "title": self.title,
            "project_root": str(self.project_root), "pid": self.owner.pid, "interface": self.owner.interface,
            "background": self.host is not None, "version": self.owner.version, "started_at": self.owner.started_at,
        }


_STATES = {"waiting_for_input": "waiting", "queued": "queued", "idle": "idle"}


def running_sessions() -> list[RunningSession]:
    hosts = {host.pid: host for host in live_hosts()}
    roots = [Path(str(item["root"])) for item in WorkspaceCatalog().list_projects()["projects"]]  # type: ignore[index,union-attr]
    roots += [Path(host.project_root) for host in hosts.values()]
    roots += [Path(item["project_root"]) for host in hosts.values() for item in host.working]
    found = []
    for root in dict.fromkeys(roots):
        links = project_session_links(root)
        for owner in links.owners():
            if is_side_session(owner.session_id):
                continue
            host = hosts.get(owner.pid)
            try:
                summary = ask_summary(links, owner, timeout=_ANSWER_SECONDS)
            except LinkError:
                summary = {"execution": "unknown"}
            state = _STATES.get(str(summary.get("execution")), "unknown" if summary.get("execution") == "unknown" else "working")
            if state == "idle" and host is not None and any(item["session_id"] == owner.session_id for item in host.working):
                state = "working"  # something runs beside the conversation
            title = str(summary.get("user_goal") or "")
            found.append(RunningSession(owner, root, host, state, " ".join(title.split())))
    return sorted(found, key=lambda item: item.owner.started_at)


def find_session(name: str) -> RunningSession | None:
    """By its id, or the start of it when that names only one."""
    sessions = running_sessions()
    exact = [item for item in sessions if item.owner.session_id == name]
    alike = [item for item in sessions if name and item.owner.session_id.startswith(name)]
    return exact[0] if exact else alike[0] if len(alike) == 1 else None


def stop_session(session: RunningSession) -> bool:
    """End what the session does. A process that only finishes this work ends with it."""
    host = session.host
    if host is not None and host.kind == "session" and all(
        item["session_id"] == session.owner.session_id for item in host.working
    ):
        return stop_host(host)
    directory = SessionDirectory(session.project_root, interface="background", operations=session_operations, answers=False, takes_over=False)
    try:
        opened = directory.open(resume=session.owner.session_id)
        if not opened.attached:
            return True  # it ended just now
        opened.service.stop_all()
        until = time.monotonic() + 10
        while opened.service.busy and time.monotonic() < until:
            time.sleep(0.1)
        return not opened.service.busy
    finally:
        directory.shutdown()


__all__ = ["RunningSession", "find_session", "running_sessions", "stop_session"]
