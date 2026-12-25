"""The TCP ports that the processes of one command listen on."""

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
        return any(_process_ports(Path("/proc", str(pid))) for pid in _family(leader))
    return False


def listening_ports(leader: int) -> frozenset[int]:
    """Those where this computer reaches the command. In a Linux sandbox there are none: its network is its own."""
    if sys.platform == "darwin":
        listed = _output(["/usr/sbin/lsof", "-nP", "-a", "-g", str(leader), "-iTCP", "-sTCP:LISTEN", "-Fn"]).splitlines()
        return frozenset(int(line.rpartition(":")[2]) for line in listed if line.startswith("n") and line.rpartition(":")[2].isdigit())
    if sys.platform.startswith("linux"):
        return frozenset(port for pid in _family(leader) if _shares_network(pid) for port in _process_ports(Path("/proc", str(pid))))
    return frozenset()


def _shares_network(pid: int) -> bool:
    try:
        return os.readlink(f"/proc/{pid}/ns/net") == os.readlink("/proc/self/ns/net")
    except OSError:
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


def _process_ports(process: Path) -> set[int]:
    """Asked of the process's own network, which in the sandbox is not that of the computer.

    The sandbox's own relay listens too, whatever the command does.
    """
    try:
        if b"/launcher.py\0" in (process / "cmdline").read_bytes():
            return set()
        opened = {os.readlink(entry) for entry in (process / "fd").iterdir()}
    except OSError:
        return set()
    ports = set()
    for table in ("tcp", "tcp6"):
        try:
            rows = (process / "net" / table).read_text().splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            fields = row.split()
            if len(fields) > 9 and fields[3] == _LISTEN and f"socket:[{fields[9]}]" in opened:
                ports.add(int(fields[1].rpartition(":")[2], 16))
    return ports


__all__ = ["listening_ports", "listens"]
