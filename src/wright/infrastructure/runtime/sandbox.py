"""Platform sandbox launchers. Never fall back to an unrestricted process."""

from __future__ import annotations

import json
import os
import platform
import shutil
import socket
import struct
import subprocess
import sys
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from ...core.local_ports import listen_on_loopback
from ...domain.gateway.runtime_protocols import EgressDecider
from ...domain.gateway.runtime_types import ExecutionPath
from ...domain.policy.permission.credentials import (
    ENV_FILE,
    ENV_TEMPLATE,
    SHELL_READS_OPENLY,
)
from ...domain.policy.permission.environment import settings_for_commands
from ...domain.policy.permission.types import InvocationGrant, InvocationIdentity
from .egress_proxy import open_tcp_lease, open_unix_lease
from .host import person_environment
from .sandbox_log import sandbox_log
from .sandbox_profile import (
    SandboxUnavailable,
    ancestors_within,
    authorized_files,
    clean_environment,
    closed_places,
    env_files,
    git_control_paths,
    profile_paths,
    runtime_roots,
    tool_environment,
)
from .shell_script import bash_launch_script

# Inside Linux's private network namespace nothing else listens, so the
# forwarder to the egress proxy can use one fixed loopback port.
NAMESPACE_EGRESS_PORT = 3128
_LOCAL_DESTINATIONS = "localhost,127.0.0.1,::1"


def egress_mode(configured: str = "proxy") -> str:
    """``proxy``: network only through the per-command egress proxy.

    ``legacy`` keeps the earlier all-or-nothing switch (``sandbox.egress``);
    Windows has no proxy mode yet and always uses it. Anything but ``legacy``
    is the proxy, the stricter of the two.
    """
    if sys.platform not in {"darwin", "linux"}:
        return "legacy"
    return "legacy" if configured.strip().lower() == "legacy" else "proxy"


def egress_environment(port: int) -> dict[str, str]:
    """Proxy settings common clients read. Clients that ignore them stay offline."""
    http = f"http://127.0.0.1:{port}"
    env = {}
    # Never a socks:// address: httpx, and with it the OpenAI and Anthropic SDKs, cannot even make
    # a client then unless the project installed an extra package.
    for name, value in (("HTTP_PROXY", http), ("HTTPS_PROXY", http), ("ALL_PROXY", http),
                        ("NO_PROXY", _LOCAL_DESTINATIONS)):
        env[name] = env[name.lower()] = value
    env.update(npm_config_proxy=http, npm_config_https_proxy=http, NODE_USE_ENV_PROXY="1",
               WRIGHT_EGRESS_PROXY=http)
    return env


def _provider() -> str:
    if sys.platform == "darwin":
        if int(platform.mac_ver()[0].split(".")[0] or 0) < 12:
            raise SandboxUnavailable("Seatbelt requires macOS 12 or newer")
        path = Path("/usr/bin/sandbox-exec")
    elif sys.platform == "linux":
        path = next((candidate for candidate in (Path("/usr/bin/bwrap"), Path("/bin/bwrap")) if candidate.is_file()), Path("/usr/bin/bwrap"))
    else:
        raise SandboxUnavailable("This platform has no Shell isolation backend")
    if not path.is_file() or path.stat().st_uid != 0 or path.stat().st_mode & 0o022:
        raise SandboxUnavailable(f"A system-owned {path.name} is required; install or enable it")
    return str(path)


@lru_cache(maxsize=1)
def _probe(provider: str) -> tuple[bool, str]:
    try:
        if sys.platform == "darwin":
            # Exercise the same shell, profile and cwd writeback as a real launch.
            # This temporary authority never enters a session or permission store.
            with TemporaryDirectory(prefix="wright-sandbox-probe-") as temporary:
                scratch = Path(temporary).resolve()
                cwd = ExecutionPath("local", str(scratch))
                grant = InvocationGrant(InvocationIdentity("sandbox-probe"), "local", cwd,
                                        frozenset({"shell"}), shell_readable=(cwd,), shell_writable=(cwd,))
                cwd_file = scratch / "cwd"
                argv = macos_argv("/usr/bin/true", grant, scratch, cwd_file)
                result = subprocess.run(argv, cwd=scratch, capture_output=True, timeout=5,
                                        env=_sandbox_environment(scratch), check=False)
                detail = result.stderr.decode("utf-8", errors="replace").strip()
                if result.returncode:
                    return False, detail or f"Sandbox shell exited with status {result.returncode}"
                if not cwd_file.is_file() or cwd_file.read_text().strip() != str(scratch):
                    return False, "Sandbox shell did not write its working directory"
                return True, detail
        argv = [provider, "--ro-bind", "/", "/", "--unshare-all", "--cap-drop", "ALL", "--die-with-parent", "--", "/usr/bin/true"]
        result = subprocess.run(argv, capture_output=True, timeout=5, env=clean_environment(), check=False)
        return result.returncode == 0, result.stderr.decode("utf-8", errors="replace").strip()
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, str(error)


_USERNS_RESTRICTED = Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns")


def _blocked_by_apparmor(provider: str) -> str:
    """Ubuntu from 23.10 on lets a program make namespaces only with an AppArmor profile of its own. Empty elsewhere."""
    try:
        if _USERNS_RESTRICTED.read_text().strip() != "1":
            return ""
    except OSError:
        return ""
    profile = f"abi <abi/4.0>,\\ninclude <tunables/global>\\nprofile bwrap {provider} flags=(unconfined) {{\\n  userns,\\n}}\\n"
    return ("This system lets Bubblewrap isolate commands only after you allow it. Run: "
            f"printf '{profile}' | sudo tee /etc/apparmor.d/bwrap && sudo apparmor_parser -r /etc/apparmor.d/bwrap")


def sandbox_status() -> dict:
    if sys.platform == "win32":
        from .windows_sandbox import status
        return status()
    try:
        provider = _provider()
        available, detail = _probe(provider)
        if not available:
            _probe.cache_clear()  # it may be allowed at any time, and Wright may run for months
            detail = "\n".join(filter(None, (detail, _blocked_by_apparmor(provider))))
    except SandboxUnavailable as error:
        available, detail = False, str(error)
    return {"platform": sys.platform, "provider": "Seatbelt" if sys.platform == "darwin" else "Bubblewrap",
            "available": available, "state": "ready" if available else "setup_required", "detail": detail}


def linux_argv(command: str, grant: InvocationGrant, scratch: Path, cwd_file: Path,
               egress: tuple[Path, Path, Path] | None = None, listeners: tuple[tuple[int, int], ...] = (),
               reachable: tuple[int, ...] = (), cache: Path | None = None,
               watched: tuple[Path, int] | None = None) -> list[str]:
    """``egress`` is (proxy socket, seccomp program, launcher) when the proxy carries the network.

    ``watched`` is (launcher, descriptor that tells the exit code of the shell): what the
    command leaves running then goes on.
    ``listeners`` are (port, descriptor) pairs of host sockets the launcher relays to the
    command's own servers. ``reachable`` are ports of this computer that the
    launcher offers on the command's own localhost. ``cache`` is the project's
    folder of downloads, which the command may write to.
    """
    program = _provider()
    readable, writable = profile_paths(grant)
    argv = [program, "--unshare-user", "--unshare-pid", "--unshare-ipc", "--unshare-uts",
            "--new-session", "--die-with-parent", "--cap-drop", "ALL"]
    direct = grant.network_enabled and egress is None
    if direct:
        # Without the socket filter a command could reach the sockets that other
        # programs keep in the shared /tmp and elsewhere. It gets a private /tmp
        # and sees only what its tools need.
        writable = [root for root in writable if root != Path("/tmp")]
        argv += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", *_needed_mounts()]
        roots, places = [*readable, *writable, *authorized_files(grant)], ()
        covered: list[Path] = [Path("/")]
        opened: tuple[Path, ...] = ()
    else:
        argv += ["--unshare-net", "--ro-bind", "/", "/", "--proc", "/proc", "--dev", "/dev"]
        # Sockets of running programs live here; NixOS also keeps its programs here.
        covered = [Path(path) for path in ("/tmp", "/run") if Path(path).is_dir()]
        for path in covered:
            argv += ["--tmpfs", str(path)]
        if Path("/run/current-system").exists():
            argv += ["--ro-bind", "/run/current-system", "/run/current-system"]
        closed = closed_places(grant)
        places, opened = tuple(path for path in closed.places if path.exists()), closed.opened
        roots = [path for path in (*readable, *writable, *authorized_files(grant)) if path not in opened]
    def bind(paths):
        for path in paths:
            argv.extend(("--bind" if path in writable else "--ro-bind", str(path), str(path)))
    bind(roots)
    locked: list[Path] = []
    if places:
        unreadable = scratch / "unreadable"
        unreadable.touch(mode=0o000)
        for path in (*places, *env_files(grant)):
            if any(path.is_relative_to(place) for place in locked) or not _shown(path, roots, covered):
                continue
            if path.is_dir():
                argv += ["--tmpfs", str(path)]
                locked.append(path)
            else:
                argv += ["--ro-bind", str(unreadable), str(path)]
        bind(opened)
    if cache is not None:
        argv += ["--bind", str(cache), str(cache)]
    covered += locked
    shown = [*roots, *opened]
    for root in runtime_roots():
        if direct or any(root.is_relative_to(path) for path in writable):
            argv += ["--ro-bind", str(root), str(root)]
    for readonly in grant.shell_readonly:
        # Elsewhere everything is read-only already, and a mount needs a place to be.
        if any(Path(readonly.value).is_relative_to(path) for path in shown):
            argv += ["--ro-bind", readonly.value, readonly.value]
    controls = [path for path in git_control_paths(grant) if path.exists()]
    # A mount point cannot be renamed, so a repository's folder cannot be swapped
    # for another one whose settings are not protected.
    # Writable roots are mounts already; another one would lay bare what is hidden inside.
    for folder in dict.fromkeys(path.parent for path in controls if path.parent not in writable):
        argv += ["--bind", str(folder), str(folder)]
    for path in controls:
        argv += ["--ro-bind", str(path), str(path)]
    hidden: list[Path] = []
    for blocked in sorted(grant.blocked_paths, key=lambda item: len(Path(item.value).parts)):
        path = Path(blocked.value)
        if any(path.is_relative_to(root) for root in hidden):
            continue
        granted = any(path.is_relative_to(root) for root in shown)
        if granted if direct else granted or (path.exists() and _shown(path, shown, covered)):
            argv += ["--tmpfs", str(path), "--remount-ro", str(path)] if path.is_dir() else ["--ro-bind", "/dev/null", str(path)]
            hidden.append(path)
    argv += ["--bind", str(scratch), str(scratch)]
    # Last, since the mounts inside these folders have to be made first.
    for path in locked:
        argv += ["--remount-ro", str(path)]
    argv += ["--chdir", grant.cwd.value]
    script = bash_launch_script(command, scratch, cwd_file)
    shell = ["/bin/bash", "--noprofile", "--norc", "-c", script]
    bridge = []
    if egress is not None:
        socket_path, filter_path, launcher = egress
        bridge = [str(NAMESPACE_EGRESS_PORT), str(socket_path), str(filter_path),
                  *(f"{port}={descriptor}" for port, descriptor in listeners), *map(str, reachable)]
    if watched is not None:
        launcher, ended = watched
        bridge = [f"ended={ended}", *bridge]
    if bridge:
        shell = [_interpreter(), "-I", "-S", str(launcher), *bridge, "--", *shell]
    return [*argv, "--", *shell]


def _needed_mounts() -> list[str]:
    """The least a command starts with: installed programs and a few system files."""
    argv = []
    files = (Path(path) for path in ("/etc/ld.so.cache", "/etc/resolv.conf", "/etc/hosts", "/etc/ssl"))
    for path in (*runtime_roots(), *(file for file in files if file.exists())):
        argv += ["--ro-bind", str(path), str(path)]
    return argv


def _shown(path: Path, roots: Iterable[Path], covered: Iterable[Path]) -> bool:
    """Whether a path is visible: the nearest mount above it shows it rather than hides it."""
    def nearest(places):
        return max((len(place.parts) for place in places if path.is_relative_to(place)), default=0)
    return nearest(roots) >= nearest(covered)


def _interpreter() -> str:
    # The real interpreter, not a venv shim: its prefix is a read-only runtime root.
    return os.path.realpath(sys.executable)


# Seatbelt lets a rule for one operation win over a rule for a whole family,
# whichever comes last. Rules that must override each other name the same ones.
_READ = "file-read* file-read-data file-read-xattr"


def macos_argv(command: str, grant: InvocationGrant, scratch: Path, cwd_file: Path,
               egress_port: int | None = None, local_servers: bool = False, cache: Path | None = None,
               mark: str = "") -> list[str]:
    """``mark`` goes into the system log with what the rules about files and the network refuse (see ``sandbox_log``)."""
    program = _provider()
    readable, writable = profile_paths(grant)
    def quote(value):
        return json.dumps(str(value), ensure_ascii=True)
    # Seatbelt matches canonical paths. Resolve trusted runtime installations and
    # private scratch, preserving the immutable paths issued by authorization.
    runtime = tuple(path.resolve() for path in runtime_roots())
    scratch = scratch.resolve()
    logged = f" (with message {quote(mark)})" if mark else ""
    profile = ['(version 1)', '(deny default)', '(allow process-fork process-exec)',
               '(allow signal (target same-sandbox))', '(allow sysctl-read)', '(allow file-read-metadata)', '(allow mach-lookup (global-name "com.apple.system.logger"))']
    if mark:
        # Closed by the default already; said again so that these are logged, and not the many others no program minds.
        profile.append(f'(deny file-write*{logged})')
        profile.append(f'(deny network-outbound{logged})')
    # Python's multiprocessing needs semaphores, and it, PyTorch, OpenMP and PostgreSQL share memory by these names.
    profile.append('(allow ipc-posix-sem)')
    profile.append(r'(allow ipc-posix-shm* (ipc-posix-name-regex #"^/(psm_|mp-|torch_|PostgreSQL\.|__KMP_REGISTERED_LIB_)"))')
    # Names of users and groups, and a lower priority (`nice`).
    profile.append('(allow mach-lookup (global-name "com.apple.system.opendirectoryd.libinfo"))')
    profile.append('(allow system-sched)')
    # What other programs were started with, their environment included, which often holds keys. Seatbelt gives
    # it out unless both of its ways are closed by name; the default covers neither. Names of programs stay visible.
    profile.append('(deny process-info*)')
    profile.append('(deny sysctl-read (sysctl-name-prefix "kern.procargs"))')
    profile.append('(allow process-info* (target same-sandbox))')
    # The last matching rule decides, so what is open comes first and each limit after it.
    # Tools read from all over the computer; writing and the network are what is confined.
    profile.append('(allow file-read*)')
    # Devices include other programs' terminals, where passwords are typed.
    profile.append('(deny file-read-data (subpath "/dev"))')
    for path in ("/dev", "/dev/null", "/dev/zero", "/dev/random", "/dev/urandom"):
        profile.append(f'(allow {_READ} (literal {quote(path)}))')
    # Terminals the command makes for the programs it runs, as test tools and `script` do; no other program's.
    own_terminal = '(require-all (regex #"^/dev/ttys[0-9]+$") (extension "com.apple.sandbox.pty"))'
    profile.append('(allow pseudo-tty)')
    profile.append(f'(allow {_READ} file-write* file-ioctl (literal "/dev/ptmx") {own_terminal})')
    # Only what the program already holds open; `> >(tee log)` writes to one.
    profile.append(f'(allow {_READ} file-write* (subpath "/dev/fd"))')
    profile.append('(allow file-write* (literal "/dev/null"))')
    # The Swift compiler links in a folder of this name whatever TMPDIR says.
    profile.append(rf'(allow {_READ} file-write* (regex #"^/private/tmp/TemporaryDirectory\.[A-Za-z0-9]+(/|$)"))')
    # A folder may be called .env too: an old virtual environment.
    profile.append(f'(deny file-read-data (require-all (vnode-type REGULAR-FILE) (regex #"/{ENV_FILE}$")){logged})')
    profile.append(f'(allow file-read-data (regex #"/{ENV_TEMPLATE}$"))')
    closed = closed_places(grant)

    def allow(path):
        access = f"{_READ} file-write*" if path in writable else _READ
        profile.append(f'(allow {access} (subpath {quote(path)}))')
    for path in (*readable, *writable, *authorized_files(grant)):
        allow(path)
    # Names and dates stay visible, or every listing of a home folder would fail.
    for path in closed.places:
        profile.append(f'(deny file-read-data file-read-xattr file-write* (subpath {quote(path)}){logged})')
    for path in closed.opened:
        allow(path)
    profile.append(f'(allow {_READ} file-write* (subpath {quote(scratch)}))')
    if cache is not None:
        profile.append(f'(allow {_READ} file-write* (subpath {quote(cache)}))')
        # Replaced by a link, the folder itself would open another place to later commands.
        profile.append(f'(deny file-write* (literal {quote(cache)}){logged})')
    for path in runtime:
        profile.append(f'(deny file-write* (subpath {quote(path)}){logged})')
    for path in grant.shell_readonly:
        profile.append(f'(deny file-write* (subpath {quote(path.value)}){logged})')
    for path in git_control_paths(grant):
        profile.append(f'(deny file-write* (subpath {quote(path)}){logged})')
    for path in grant.blocked_paths:
        profile.append(f'(deny {_READ} file-write* (subpath {quote(path.value)}){logged})')
    # Seatbelt rules follow paths, so a renamed parent would carry a boundary
    # out of its rule. Children of these directories remain writable.
    bounded = (*(Path(item.value) for item in (*grant.shell_readonly, *grant.blocked_paths)), *git_control_paths(grant),
               *closed.places)
    parents = dict.fromkeys(parent for path in bounded for parent in ancestors_within(path.parent, [*writable, scratch]))
    for path in parents:
        profile.append(f'(deny file-write* (literal {quote(path)}){logged})')
    if egress_port is not None:
        # The egress proxy's listener for this command is the only reachable
        # endpoint; there is no DNS or other socket access.
        profile.append(f'(allow network-outbound (remote ip "localhost:{int(egress_port)}"))')
        # Programs written in Go have macOS check certificates. The service may fetch
        # what a certificate names, past the proxy; without it none of them connects.
        profile.append('(allow mach-lookup (global-name "com.apple.trustd.agent"))')
    elif grant.network_enabled:
        profile.append('(allow network*)')
        # A rule for one operation, as the denial above, wins over one for a family.
        profile.append('(allow network-outbound)')
    if local_servers and (egress_port is not None or not grant.network_enabled):
        # Seatbelt cannot tell this command's own servers from other programs',
        # so this opens every local port. "localhost" covers all addresses of this
        # computer, so a server listening on 0.0.0.0 may be reached from outside.
        profile.append('(allow network-bind network-inbound (local ip "localhost:*"))')
        profile.append('(allow network-outbound (remote ip "localhost:*"))')
    else:
        # Only what this command declared and what the session's commands serve.
        for port in grant.listen_ports:
            profile.append(f'(allow network-bind network-inbound (local ip "localhost:{int(port)}"))')
        for port in (*grant.listen_ports, *(grant.reachable_ports if egress_port is not None else ())):
            profile.append(f'(allow network-outbound (remote ip "localhost:{int(port)}"))')
    # Programs talk to their own helpers through sockets in TMPDIR or the home folder, as tsx and
    # gpg-agent do. Only the session's commands write there; /tmp has the user's ssh-agent.
    for path in dict.fromkeys((scratch, *([Path(grant.temporary).resolve()] if grant.temporary else ()), *([cache] if cache else ()))):
        profile.append(f'(allow network-bind network-inbound (local unix-socket (subpath {quote(path)})))')
        profile.append(f'(allow network-outbound (remote unix-socket (subpath {quote(path)})))')
    # Headless Chromium, which browser tests run, hands its processes their ports under this name
    # and ends at once without it. Another Chromium answers only the processes it started.
    profile.append(r'(allow mach-register mach-lookup (global-name-regex #"^org\.chromium\.Chromium\.MachPortRendezvousServer\.[0-9]+$"))')
    # How macOS tells of changed files. Refused, Node reports too many open files,
    # and development servers and test watchers do not notice an edit.
    profile.append('(allow mach-lookup (global-name "com.apple.FSEvents"))')
    script = bash_launch_script(command, scratch, cwd_file)
    return [program, "-p", "\n".join(profile), "/bin/bash", "--noprofile", "--norc", "-c", script]


def offline_socket_filter() -> bytes:
    """Block new sockets, including pathname Unix sockets exposed by a bind.

    Namespace isolation alone does not prevent accessing host Unix sockets.
    Anonymous socket pairs for child-process IPC stay available.
    """
    architecture = platform.machine().lower()
    definitions = {"x86_64": (0xC000003E, 41), "amd64": (0xC000003E, 41), "aarch64": (0xC00000B7, 198), "arm64": (0xC00000B7, 198)}
    if architecture not in definitions:
        raise SandboxUnavailable("Offline seccomp isolation is unsupported on this CPU")
    audit_arch, socket_syscall = definitions[architecture]
    instructions = [(0x20, 0, 0, 4), (0x15, 1, 0, audit_arch), (0x06, 0, 0, 0x80000000),
                    (0x20, 0, 0, 0), (0x35, 0, 1, 0x40000000), (0x06, 0, 0, 0x80000000),
                    (0x15, 0, 1, socket_syscall), (0x06, 0, 0, 0x00050001),
                    (0x15, 0, 1, 425), (0x06, 0, 0, 0x00050001), (0x06, 0, 0, 0x7FFF0000)]
    return b"".join(struct.pack("<HBBI", *instruction) for instruction in instructions)


_SYSCALLS = {
    # audit arch, socket, ptrace, process_vm_readv, process_vm_writev, io_uring_setup
    "x86_64": (0xC000003E, 41, 101, 310, 311, 425), "amd64": (0xC000003E, 41, 101, 310, 311, 425),
    "aarch64": (0xC00000B7, 198, 117, 270, 271, 425), "arm64": (0xC00000B7, 198, 117, 270, 271, 425),
}
_KILL, _EPERM, _ALLOW = 0x80000000, 0x00050001, 0x7FFF0000


def egress_socket_filter() -> bytes:
    """Seccomp program for commands whose network is the egress proxy.

    New sockets may only be AF_INET/AF_INET6, which in the private network
    namespace reach nothing but ``lo`` (and the forwarder on it). Unix,
    netlink and packet sockets, io_uring, ptrace and cross-process memory
    access stay blocked, so the command can neither reach host sockets nor
    take over the unconfined forwarder.
    """
    architecture = platform.machine().lower()
    if architecture not in _SYSCALLS:
        raise SandboxUnavailable("Seccomp isolation is unsupported on this CPU")
    audit_arch, socket_nr, *blocked = _SYSCALLS[architecture]
    head = [(0x20, 0, 0, 4), (0x15, 1, 0, audit_arch), (0x06, 0, 0, _KILL),
            (0x20, 0, 0, 0), (0x35, 0, 1, 0x40000000), (0x06, 0, 0, _KILL)]
    body = []
    for number in blocked:
        body += [(0x15, 0, 1, number), (0x06, 0, 0, _EPERM)]
    body.append((0x06, 0, 0, _ALLOW))
    # socket(): load args[0] (the address family) and allow only inet families.
    socket_check = [(0x20, 0, 0, 16), (0x15, 2, 0, socket.AF_INET), (0x15, 1, 0, socket.AF_INET6),
                    (0x06, 0, 0, _EPERM), (0x06, 0, 0, _ALLOW)]
    jump = [(0x15, len(body), 0, socket_nr)]
    instructions = [*head, *jump, *body, *socket_check]
    return b"".join(struct.pack("<HBBI", *instruction) for instruction in instructions)


class _OwnServers:
    """Lets a command through to the servers of its session; everything else is up to the usual decider."""

    def __init__(self, decider: EgressDecider, ports: frozenset[int]):
        self._decider, self._ports = decider, ports

    def _own(self, host: str, port: int) -> bool:
        return port in self._ports and host in {"127.0.0.1", "localhost", "::1"}

    def decide(self, host: str, port: int, *, private: bool) -> bool:
        return self._own(host, port) or self._decider.decide(host, port, private=private)

    def still_allowed(self, host: str, port: int, *, private: bool) -> bool:
        return self._own(host, port) or self._decider.still_allowed(host, port, private=private)


# Linux parent-death signals belong to the spawning thread. Tool workers are
# short lived, so all native launches use an owner that lives with the runtime.
_PROCESS_OWNER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="wright-sandbox-owner")


def _spawn(argv, cwd, env, *, pass_fds=(), interactive=False, mark=""):
    """``sandbox_mark`` of the process finds in the system log what the command was refused."""
    process = _PROCESS_OWNER.submit(subprocess.Popen, argv, cwd=cwd,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.PIPE if interactive else subprocess.DEVNULL,
        env=env, bufsize=-1 if interactive else 0,
        start_new_session=True, pass_fds=pass_fds).result()
    if mark:
        process.sandbox_mark = mark
    return process


def _spawn_watched(argv_for: Callable[[tuple[Path, int]], list[str]], scratch: Path, cwd, env, *, pass_fds=()):
    """Start a Linux command whose launcher stays for what the shell leaves running.

    ``shell_ended`` of the process is a descriptor to read the shell's exit code from.
    """
    launcher = scratch / "launcher.py"
    shutil.copyfile(Path(__file__).with_name("sandbox_launcher.py"), launcher)
    reading, writing = os.pipe()
    try:
        os.set_blocking(reading, False)
        process = _spawn(argv_for((launcher, writing)), cwd, env, pass_fds=(*pass_fds, writing))
    except BaseException:
        os.close(reading)
        raise
    finally:
        os.close(writing)
    process.shell_ended = reading
    return process


# Stand-ins for programs that macOS refuses in a sandbox: setuid ones, and those that start a sandbox of their own.
_MACOS_SHIMS = Path(__file__).with_name("macos_shims")


def _sandbox_environment(scratch: Path, temporary: str = "", home: Path | None = None) -> dict[str, str]:
    env = {**settings_for_commands(person_environment()), **clean_environment()}
    temporary = temporary or str(scratch)
    # Homebrew git reads <prefix>/etc/gitconfig, which can hold credentials or name programs to run.
    env.update(tool_environment() if SHELL_READS_OPENLY else {})
    env.update(HOME=str(home or scratch), TMPDIR=temporary, TMP=temporary, TEMP=temporary, GIT_CONFIG_NOSYSTEM="1")
    if home is not None:
        # What an earlier command installed there; the user's own programs come first.
        installed = (str(home / folder) for folder in (".local/bin", ".cargo/bin", "go/bin"))
        env["PATH"] = os.pathsep.join((env.get("PATH") or os.defpath, *installed))
        if (home / ".rustup" / "toolchains").is_dir():
            # The user's toolchains are linked there, and a command can add another.
            env.pop("RUSTUP_HOME", None)
    if sys.platform == "darwin":
        env["WRIGHT_PYTHON"] = _interpreter()  # for the stand-ins
        env["PATH"] = os.pathsep.join((str(_MACOS_SHIMS), env.get("PATH") or os.defpath))
        # A sandboxed command cannot open a window. matplotlib would try to, and abort, even to save a file.
        env["MPLBACKEND"] = "Agg"
    return env


def launch(
    command: str, grant: InvocationGrant, scratch: Path, cwd_file: Path, *,
    egress: EgressDecider | None = None, egress_setting: str = "proxy",
    local_servers: bool = False, cache: Path | None = None, home: Path | None = None, interactive: bool = False,
):
    """Start the command; returns ``(process, egress lease or None)``.

    In proxy mode the command reaches the network only through a lease that
    ``egress`` decides for; without a decider it runs offline. ``local_servers``
    opens localhost on macOS; on Linux a command has a localhost of its own.
    ``home`` is the command's home folder, inside ``cache``; without one it is ``scratch``.
    An ``interactive`` command has a pipe as its input and never gets the network.
    """
    if interactive:
        if sys.platform == "win32" or grant.network_enabled or egress is not None:
            raise SandboxUnavailable("An interactive command runs offline, on macOS or Linux")
        return _spawn_offline(command, grant, scratch, cwd_file, cache, home, interactive=True), None
    if grant.listen_ports and egress_mode(egress_setting) != "proxy":
        raise SandboxUnavailable("Listening on a port needs macOS or Linux and the sandbox.egress setting at its default")
    if sys.platform == "win32":
        from .windows_sandbox import launch as windows_launch
        return windows_launch(command, grant, scratch, cwd_file), None
    if egress_mode(egress_setting) == "proxy":
        return _launch_with_egress(command, grant, scratch, cwd_file, egress, local_servers, cache, home)
    if sys.platform == "linux" and not grant.network_enabled:
        return _spawn_offline(command, grant, scratch, cwd_file, cache, home), None
    env = _sandbox_environment(scratch, grant.temporary, home)
    if sys.platform == "darwin":
        mark = sandbox_log.mark()
        argv = macos_argv(command, grant, scratch, cwd_file, local_servers=local_servers, cache=cache, mark=mark)
        return _spawn(argv, grant.cwd.value, env, mark=mark), None
    return _spawn_watched(
        lambda watched: linux_argv(command, grant, scratch, cwd_file, cache=cache, watched=watched),
        scratch, grant.cwd.value, env,
    ), None


def _spawn_offline(command: str, grant: InvocationGrant, scratch: Path, cwd_file: Path, cache: Path | None,
                   home: Path | None, *, interactive: bool = False):
    env = _sandbox_environment(scratch, grant.temporary, home)
    if sys.platform == "darwin":
        mark = sandbox_log.mark()
        argv = macos_argv(command, grant, scratch, cwd_file, cache=cache, mark=mark)
        return _spawn(argv, grant.cwd.value, env, interactive=interactive, mark=mark)
    filter_path = scratch / "socket-filter.bpf"
    filter_path.write_bytes(offline_socket_filter())
    with filter_path.open("rb") as descriptor:
        number = descriptor.fileno()

        def argv_for(watched: tuple[Path, int] | None) -> list[str]:
            argv = linux_argv(command, grant, scratch, cwd_file, cache=cache, watched=watched)
            return [argv[0], "--seccomp", str(number), *([] if "--unshare-net" in argv else ["--unshare-net"]), *argv[1:]]

        if interactive:  # its user holds the process itself, and nothing goes on without it
            return _spawn(argv_for(None), grant.cwd.value, env, pass_fds=(number,), interactive=True)
        return _spawn_watched(argv_for, scratch, grant.cwd.value, env, pass_fds=(number,))


def _launch_with_egress(command: str, grant: InvocationGrant, scratch: Path, cwd_file: Path,
                        decider: EgressDecider | None, local_servers: bool = False, cache: Path | None = None,
                        home: Path | None = None):
    # In proxy mode ``network_enabled`` only tells the decider that the command
    # was approved for every public host; the sandbox itself never opens up.
    grant = replace(grant, network_enabled=False)
    env = _sandbox_environment(scratch, grant.temporary, home)
    lease = None
    if grant.listen_ports and decider is None:
        raise SandboxUnavailable("Listening on a port is off while the sandbox network is denied")
    listeners: list[tuple[int, socket.socket]] = []
    try:
        if sys.platform == "darwin":
            port = None
            if decider is not None:
                lease = open_tcp_lease(decider)
                port = lease.port
                env.update(egress_environment(port))
            mark = sandbox_log.mark()
            argv = macos_argv(command, grant, scratch, cwd_file, egress_port=port, local_servers=local_servers,
                              cache=cache, mark=mark)
            return _spawn(argv, grant.cwd.value, env, mark=mark), lease
        if decider is None:
            # Offline: the same launcher and confinement, with nothing behind the bridge.
            return _spawn_offline(command, grant, scratch, cwd_file, cache, home), None
        bridge = scratch / "egress"
        bridge.mkdir(mode=0o700)
        filter_path = bridge / "socket-filter.bpf"
        filter_path.write_bytes(egress_socket_filter())
        # A command that serves on a port takes it over inside its namespace.
        reachable = tuple(port for port in grant.reachable_ports if port not in (*grant.listen_ports, NAMESPACE_EGRESS_PORT))
        decider = _OwnServers(decider, frozenset(reachable)) if reachable else decider
        lease = open_unix_lease(decider, bridge / "proxy.sock")
        env.update(egress_environment(NAMESPACE_EGRESS_PORT))
        # A socket keeps the namespace it was made in: these listen on the host, and
        # the launcher's relay inside passes each connection to the command's server.
        for port in grant.listen_ports:
            if port == NAMESPACE_EGRESS_PORT:
                raise SandboxUnavailable(f"Port {port} is taken inside the sandbox; use another one")
            listeners.append((port, listen_on_loopback(port)))
        descriptors = tuple((port, listener.fileno()) for port, listener in listeners)
        return _spawn_watched(
            lambda watched: linux_argv(
                command, grant, scratch, cwd_file, egress=(bridge / "proxy.sock", filter_path, watched[0]),
                listeners=descriptors, reachable=reachable, cache=cache, watched=watched,
            ),
            scratch, grant.cwd.value, env, pass_fds=tuple(item[1] for item in descriptors),
        ), lease
    except BaseException:
        if lease is not None:
            lease.close()
        raise
    finally:
        for _, listener in listeners:
            listener.close()


class LocalSandboxControl:
    def status(self) -> dict:
        _probe.cache_clear()
        return sandbox_status()

    def initialize(self, *, cleanup: bool = False) -> dict:
        if sys.platform == "win32":
            from .windows_sandbox import initialize
            return initialize(cleanup=cleanup)
        _probe.cache_clear()
        return sandbox_status()
