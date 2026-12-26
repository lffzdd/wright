"""``ps``, ``pgrep`` and ``pkill`` for sandboxed commands on macOS. Run as a script, by ``macos_shims``.

macOS starts no setuid program such as its own ``ps`` in a sandbox, and
``pgrep`` asks a service that also gives the arguments of every other program,
which may hold secrets. This reads the kernel's list instead: every process
with its name, and the arguments of those that the command started.

It knows what scripts and tools commonly ask for, not every option.
"""

from __future__ import annotations

import ctypes
import os
import pwd
import re
import signal
import struct
import sys
import time
from dataclasses import dataclass, field

_KERN, _PROC, _PROC_ALL, _PROCARGS2 = 1, 14, 0, 49
_ENTRY = 648  # sizeof(struct kinfo_proc)
_STATES = {1: "I", 2: "R", 3: "S", 4: "T", 5: "Z"}
_libc = ctypes.CDLL(None, use_errno=True)


@dataclass
class Process:
    pid: int
    ppid: int
    pgid: int
    uid: int
    tty: int
    state: str
    started: float
    name: str
    path: str = ""
    args: list[str] = field(default_factory=list)

    @property
    def command(self) -> str:
        text = " ".join(self.args) if self.args else f"({self.name})"
        return re.sub(r"[\x00-\x1f\x7f]", lambda found: f"\\{ord(found[0]):03o}", text)  # one line for each


def _sysctl(*name: int) -> bytes:
    numbers = (ctypes.c_int * len(name))(*name)
    size = ctypes.c_size_t(0)
    if _libc.sysctl(numbers, len(name), None, ctypes.byref(size), None, 0):
        return b""
    size.value += size.value // 8 + 4096  # more may have started since
    found = ctypes.create_string_buffer(size.value)
    if _libc.sysctl(numbers, len(name), found, ctypes.byref(size), None, 0):
        return b""
    return found.raw[: size.value]


def processes() -> list[Process]:
    found, listed = _sysctl(_KERN, _PROC, _PROC_ALL, 0), []
    for start in range(0, len(found) - _ENTRY + 1, _ENTRY):
        entry = found[start:start + _ENTRY]
        seconds, micros = struct.unpack_from("<qi", entry, 0)
        ppid, pgid = struct.unpack_from("<ii", entry, 560)
        process = Process(
            pid=struct.unpack_from("<i", entry, 40)[0], ppid=ppid, pgid=pgid, uid=struct.unpack_from("<I", entry, 420)[0],
            tty=struct.unpack_from("<i", entry, 572)[0], state=_STATES.get(entry[36], "?"), started=seconds + micros / 1e6,
            name=entry[243:260].split(b"\0")[0].decode(errors="replace"),
        )
        _add_arguments(process)
        listed.append(process)
    return sorted(listed, key=lambda process: process.pid)


def _add_arguments(process: Process) -> None:
    found = _sysctl(_KERN, _PROCARGS2, process.pid)
    if len(found) < 5:
        return
    path, _, rest = found[4:].partition(b"\0")
    count = struct.unpack_from("<i", found)[0]
    process.path = path.decode(errors="replace")
    process.args = [part.decode(errors="replace") for part in rest.lstrip(b"\0").split(b"\0")[:count]]


def _usage(pid: int) -> tuple[int, int, float]:
    """Resident and virtual bytes and seconds of processor time; zeros for other programs."""
    info = ctypes.create_string_buffer(96)
    if _libc.proc_pidinfo(pid, 4, ctypes.c_uint64(0), info, 96) < 96:
        return 0, 0, 0.0
    virtual, resident, user, system = struct.unpack_from("<QQQQ", info)
    ticks = (ctypes.c_uint32 * 2)()
    _libc.mach_timebase_info(ticks)
    return resident, virtual, (user + system) * ticks[0] / ticks[1] / 1e9


def _user(uid: int) -> str:
    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return str(uid)


def _tty(device: int) -> str:
    if device == -1:
        return "??"
    try:
        return os.path.basename(_devname(device, 0o020000) or b"??").decode() or "??"
    except (OSError, ValueError):
        return "??"


_devname = _libc.devname
_devname.restype, _devname.argtypes = ctypes.c_char_p, [ctypes.c_int32, ctypes.c_uint16]


def _elapsed(process: Process) -> str:
    seconds = max(0, int(time.time() - process.started))
    days, hours, minutes = seconds // 86400, seconds // 3600 % 24, seconds // 60 % 60
    clock = f"{minutes:02}:{seconds % 60:02}"
    return f"{days}-{hours:02}:{clock}" if days else f"{hours:02}:{clock}" if hours else clock


def _processor_time(process: Process) -> str:
    seconds = _usage(process.pid)[2]
    return f"{int(seconds // 60)}:{seconds % 60:05.2f}"


def _share(process: Process) -> str:
    return f"{100 * _usage(process.pid)[2] / max(0.01, time.time() - process.started):.1f}"


def _memory_share(process: Process) -> str:
    return f"{100 * _usage(process.pid)[0] / (os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES')):.1f}"


def _started(process: Process) -> str:
    recent = time.time() - process.started < 86400
    return time.strftime("%I:%M%p" if recent else "%d%b%y", time.localtime(process.started)).lstrip("0")


_COLUMNS = {
    "pid": ("PID", lambda p: str(p.pid)), "ppid": ("PPID", lambda p: str(p.ppid)), "pgid": ("PGID", lambda p: str(p.pgid)),
    "uid": ("UID", lambda p: str(p.uid)), "user": ("USER", lambda p: _user(p.uid)), "stat": ("STAT", lambda p: p.state),
    "tty": ("TTY", lambda p: _tty(p.tty)), "start": ("STARTED", _started), "etime": ("ELAPSED", _elapsed),
    "lstart": ("STARTED", lambda p: time.ctime(p.started)), "time": ("TIME", _processor_time),
    "%cpu": ("%CPU", _share), "%mem": ("%MEM", _memory_share),
    "rss": ("RSS", lambda p: str(_usage(p.pid)[0] // 1024)), "vsz": ("VSZ", lambda p: str(_usage(p.pid)[1] // 1024)),
    "comm": ("COMM", lambda p: p.path or p.name), "ucomm": ("UCOMM", lambda p: p.name), "command": ("COMMAND", lambda p: p.command),
}
_ALIASES = {"args": "command", "pcpu": "%cpu", "pmem": "%mem", "state": "stat", "tt": "tty", "vsize": "vsz", "cputime": "time",
            "stime": "start", "ruser": "user", "ruid": "uid", "pgrp": "pgid"}
_LEFT = {"USER", "STAT", "TTY", "STARTED", "COMM", "UCOMM", "COMMAND"}


def _numbers(text: str) -> set[int]:
    return {int(part) for part in re.split(r"[,\s]+", text) if part}


def _users(text: str) -> set[int]:
    return {int(part) if part.isdigit() else pwd.getpwnam(part).pw_uid for part in re.split(r"[,\s]+", text) if part}


def _columns(text: str) -> list[tuple[str, str]]:
    columns = []
    for part in re.split(r",|\s+", text):
        name, given, title = part.partition("=")
        if not name:
            continue
        name = _ALIASES.get(name.lower(), name.lower())
        if name not in _COLUMNS:
            raise ValueError(f"{name}: keyword not found")
        columns.append((name, title if given else _COLUMNS[name][0]))
    return columns


def ps(arguments: list[str]) -> int:
    everybody = without_terminal = False
    pids: set[int] | None = None
    uids: set[int] | None = None
    chosen: list[tuple[str, str]] = []
    layout = "pid,tty,time,command"
    waiting = list(arguments)
    first = True
    while waiting:
        letters = waiting.pop(0)
        if not letters.startswith("-") and not first:
            pids = (pids or set()) | _numbers(letters)
            continue
        first = False
        if letters.isdigit():
            pids = (pids or set()) | _numbers(letters)
            continue
        letters = letters.lstrip("-")
        while letters:
            letter, letters = letters[0], letters[1:]
            if letter in "opuUgtOG" and not (letter == "u" and not arguments[0].startswith("-")):
                if letter == "u" and (letters == "x" or (not letters and not waiting)):  # `ps -aux` is not for a user x
                    without_terminal = without_terminal or bool(letters)
                    letters = ""
                    layout = "user,pid,%cpu,%mem,vsz,rss,tty,stat,start,time,command"
                    continue
                value, letters = letters or (waiting.pop(0) if waiting else ""), ""
                if letter in "oO":
                    chosen += _columns(value)
                elif letter == "p":
                    pids = (pids or set()) | _numbers(value)
                elif letter in "uU":
                    uids = _users(value)
                else:
                    raise ValueError(f"-{letter} is not available in Wright's sandbox")
            elif letter in "Ae":
                everybody = without_terminal = True
            elif letter == "a":
                everybody = True
            elif letter == "x":
                without_terminal = True
            elif letter == "u":
                layout = "user,pid,%cpu,%mem,vsz,rss,tty,stat,start,time,command"
            elif letter == "f":
                layout = "uid,pid,ppid,%cpu,start,tty,time,command"
            elif letter == "j":
                layout = "user,pid,ppid,pgid,stat,tty,time,command"
            elif letter == "l":
                layout = "uid,pid,ppid,%cpu,vsz,rss,stat,tty,time,command"
            elif letter not in "wcrmhSTvE":
                raise ValueError(f"illegal option -- {letter}")
    shown = []
    for process in processes():
        if pids is not None or uids is not None:
            keep = process.pid in (pids or ()) or process.uid in (uids or ())
        else:
            keep = (everybody or process.uid == os.getuid()) and (without_terminal or process.tty != -1)
        if keep:
            shown.append(process)
    columns = chosen or _columns(layout)
    rows = [[_COLUMNS[name][1](process) for name, _ in columns] for process in shown]
    titles = [title for _, title in columns]
    widths = [max(map(len, column)) for column in zip(titles, *rows, strict=True)]
    for row in ([titles] if any(titles) else []) + rows:
        cells = [text.ljust(width) if _COLUMNS[name][0] in _LEFT else text.rjust(width)
                 for text, width, (name, _) in zip(row, widths, columns, strict=True)]
        print(" ".join(cells).rstrip())
    return 0 if shown else 1


def _signal(text: str) -> int | None:
    if text.isdigit():
        return int(text)
    found = getattr(signal, f"SIG{text.upper().removeprefix('SIG')}", None)
    return int(found) if isinstance(found, signal.Signals) else None


def pgrep(arguments: list[str], *, kill: bool) -> int:
    flags, values, patterns = set(), {}, []
    number = int(signal.SIGTERM)
    waiting = list(arguments)
    if kill and waiting and waiting[0].startswith("-") and (sent := _signal(waiting[0][1:])) is not None:
        number = sent
        waiting.pop(0)
    while waiting:
        letters = waiting.pop(0)
        if letters == "--":
            patterns += waiting
            break
        if not letters.startswith("-") or letters == "-":
            patterns.append(letters)
            continue
        letters = letters[1:]
        while letters:
            letter, letters = letters[0], letters[1:]
            if letter in "PguUd":
                values[letter], letters = letters or (waiting.pop(0) if waiting else ""), ""
            elif letter in "aflinovxqI":
                flags.add(letter)
            else:
                raise ValueError(f"illegal option -- {letter}")
    if not patterns and not set(values) - {"d"}:
        raise ValueError("no matching criteria specified")
    everything = processes()
    by_pid = {process.pid: process for process in everything}
    ours, current = set(), os.getpid()
    while current in by_pid and current not in ours:
        ours.add(current)
        current = by_pid[current].ppid
    compiled = [re.compile(f"(?:{pattern})", re.IGNORECASE if "i" in flags else 0) for pattern in patterns]

    def matches(process: Process) -> bool:
        text = " ".join(process.args) if "f" in flags and process.args else process.name
        found = not compiled or any(p.fullmatch(text) if "x" in flags else p.search(text) for p in compiled)
        if "P" in values:
            found = found and process.ppid in _numbers(values["P"])
        if "g" in values:
            found = found and process.pgid in _numbers(values["g"])
        for letter in "uU":
            if letter in values:
                found = found and process.uid in _users(values[letter])
        return found != ("v" in flags)

    found = [process for process in everything
             if process.pid != os.getpid() and ("a" in flags or process.pid not in ours) and matches(process)]
    if found and flags & {"n", "o"}:
        found = [(max if "n" in flags else min)(found, key=lambda process: process.started)]
    if not found:
        return 1
    if kill:
        failed = 0
        for process in found:
            try:
                os.kill(process.pid, number)
            except ProcessLookupError:
                continue
            except PermissionError:
                failed += 1
                print(f"pkill: signalling pid {process.pid}: Operation not permitted", file=sys.stderr)
        return 0 if failed < len(found) else 1
    if "q" not in flags:
        lines = [f"{p.pid} {p.command if 'f' in flags else p.name}" if "l" in flags else str(p.pid) for p in found]
        print(values.get("d", "\n").join(lines))
    return 0


def main() -> int:
    name, arguments = sys.argv[1], sys.argv[2:]
    try:
        return ps(arguments) if name == "ps" else pgrep(arguments, kill=name == "pkill")
    except (ValueError, KeyError, re.error) as exc:
        print(f"{name}: {exc}", file=sys.stderr)
        return 1 if name == "ps" else 2


if __name__ == "__main__":
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    sys.exit(main())
