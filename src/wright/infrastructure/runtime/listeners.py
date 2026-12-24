"""Whether the processes of one command listen on a TCP port."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

_LISTEN = "0A"


def listens(leader: int) -> bool:
    """Whether the command that ``leader`` started is a server. False where it cannot be told."""
    if sys.platform == "darwin":
        return bool(_output(["/usr/sbin/lsof", "-nP", "-a", "-g", str(leader), "-iTCP", "-sTCP:LISTEN", "-t"]).strip())
    if sys.platform.startswith("linux"):
        return any(_process_listens(Path("/proc", str(pid))) for pid in _family(leader))
    return False


def _output(argv: list[str]) -> str:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=5, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _family(leader: int) -> set[int]:
    """The members of the group and all their descendants: the sandbox starts a session of its own."""
    parents: dict[int, int] = {}
    family = {leader}
    for line in _output(["ps", "-ax", "-o", "pid=,ppid=,pgid="]).splitlines():
        pid, parent, group = map(int, line.split())
        parents[pid] = parent
        if group == leader:
            family.add(pid)
    grown = True
    while grown:
        found = {pid for pid, parent in parents.items() if parent in family} - family
        family |= found
        grown = bool(found)
    return family


def _process_listens(process: Path) -> bool:
    """Asked of the process's own network, which in the sandbox is not that of the computer.

    The sandbox's own relay listens too, whatever the command does.
    """
    try:
        if b"/launcher.py\0" in (process / "cmdline").read_bytes():
            return False
        opened = {os.readlink(entry) for entry in (process / "fd").iterdir()}
    except OSError:
        return False
    for table in ("tcp", "tcp6"):
        try:
            rows = (process / "net" / table).read_text().splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            fields = row.split()
            if len(fields) > 9 and fields[3] == _LISTEN and f"socket:[{fields[9]}]" in opened:
                return True
    return False


__all__ = ["listens"]
