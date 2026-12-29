"""How sandbox launchers confine a command to its egress proxy (no real sandbox)."""

import ast
import json
import os
import socket
import struct
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from tests.runtime_helpers import posix_only
from wright.domain.gateway.runtime_types import ExecutionPath
from wright.domain.policy.permission.types import InvocationGrant, InvocationIdentity
from wright.infrastructure.runtime import sandbox
from wright.infrastructure.runtime.local import (
    LocalExecutionBackend,
    LocalProcessHandle,
)


@pytest.fixture
def grant(tmp_path):
    cwd = ExecutionPath("local", str(tmp_path))
    return InvocationGrant(InvocationIdentity("s"), "local", cwd, frozenset({"shell"}), shell_readable=(cwd,),
                           shell_writable=(cwd,), command="true", network_enabled=True)


def _network_rules(profile, scratch):
    """Rules that open the network. Unix sockets reach none, as long as they are in the command's own folder."""
    rules = [line for line in profile.splitlines() if "network" in line and not line.startswith("(deny ")]
    local = [line for line in rules if "unix-socket" in line]
    assert len(local) == 2 and all(f'unix-socket (subpath {json.dumps(str(scratch.resolve()))})' in line for line in local)
    return [line for line in rules if line not in local]


def test_macos_profile_reaches_only_the_proxy_port(monkeypatch, grant, tmp_path):
    monkeypatch.setattr(sandbox, "_provider", lambda: "/usr/bin/sandbox-exec")
    profile = sandbox.macos_argv("true", grant, tmp_path, tmp_path / "cwd", egress_port=40123)[2]
    assert '(allow network-outbound (remote ip "localhost:40123"))' in profile
    assert "(allow network*)" not in profile and "mDNSResponder" not in profile
    assert len(_network_rules(profile, tmp_path)) == 1 and "com.apple.trustd.agent" in profile
    legacy = sandbox.macos_argv("true", grant, tmp_path, tmp_path / "cwd")[2]
    assert "(allow network*)" in legacy


def test_macos_profile_reaches_the_session_servers_only_when_there_is_a_network(monkeypatch, grant, tmp_path):
    monkeypatch.setattr(sandbox, "_provider", lambda: "/usr/bin/sandbox-exec")
    grant = replace(grant, network_enabled=False, reachable_ports=(5173,))
    rule = '(allow network-outbound (remote ip "localhost:5173"))'
    assert rule in sandbox.macos_argv("true", grant, tmp_path, tmp_path / "cwd", egress_port=40123)[2]
    assert not _network_rules(sandbox.macos_argv("true", grant, tmp_path, tmp_path / "cwd")[2], tmp_path)


def test_linux_launcher_is_told_which_session_servers_to_offer(monkeypatch, grant, tmp_path):
    monkeypatch.setattr(sandbox, "_provider", lambda: "/usr/bin/bwrap")
    egress = (tmp_path / "proxy.sock", tmp_path / "filter.bpf", tmp_path / "launcher.py")
    argv = sandbox.linux_argv("true", grant, tmp_path, tmp_path / "cwd", egress=egress, listeners=((8000, 7),), reachable=(5173,))
    assert argv[argv.index(str(egress[1])) + 1:][:3] == ["8000=7", "5173", "--"]


def test_linux_proxy_mode_keeps_the_network_namespace_and_runs_the_launcher(monkeypatch, grant, tmp_path):
    monkeypatch.setattr(sandbox, "_provider", lambda: "/usr/bin/bwrap")
    egress = (tmp_path / "egress/proxy.sock", tmp_path / "egress/filter.bpf", tmp_path / "egress/launcher.py")
    argv = sandbox.linux_argv("true", grant, tmp_path, tmp_path / "cwd", egress=egress)
    assert "--unshare-net" in argv and "--seccomp" not in argv
    tail = argv[argv.index("--", argv.index("--chdir")) + 1:]
    assert tail[1:4] == ["-I", "-S", str(egress[2])]
    assert tail[4:7] == [str(sandbox.NAMESPACE_EGRESS_PORT), str(egress[0]), str(egress[1])]
    assert tail[7] == "--" and tail[8] == "/bin/bash"


def test_linux_launcher_stays_for_what_the_shell_leaves_running(monkeypatch, grant, tmp_path):
    monkeypatch.setattr(sandbox, "_provider", lambda: "/usr/bin/bwrap")
    watched = (tmp_path / "launcher.py", 11)
    argv = sandbox.linux_argv("true", grant, tmp_path, tmp_path / "cwd", watched=watched)
    assert argv[argv.index(str(watched[0])) + 1:][:3] == ["ended=11", "--", "/bin/bash"]
    egress = (tmp_path / "proxy.sock", tmp_path / "filter.bpf", watched[0])
    argv = sandbox.linux_argv("true", grant, tmp_path, tmp_path / "cwd", egress=egress, watched=watched)
    assert argv[argv.index(str(watched[0])) + 1:][:2] == ["ended=11", str(sandbox.NAMESPACE_EGRESS_PORT)]


@posix_only
@pytest.mark.parametrize("told", [True, False])
def test_the_shell_has_ended_when_the_sandbox_says_so(tmp_path, told):
    """The sandbox itself ends later, with what the shell left running. One that fails to start says nothing."""
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    reading, writing = os.pipe()
    os.set_blocking(reading, False)
    script = f"printf 3 >&{writing}; exec {writing}>&-; sleep 1; exit 5" if told else "exit 126"
    process = subprocess.Popen(["/bin/bash", "-c", script], stdout=subprocess.PIPE, start_new_session=True, pass_fds=(writing,))
    os.close(writing)
    process.shell_ended = reading
    handle = LocalProcessHandle(process, LocalExecutionBackend(tmp_path, lambda: tmp_path), scratch / "cwd")
    try:
        assert handle.wait(timeout=10) == handle.poll() == handle.returncode == (3 if told else 126)
        assert handle.group_alive() is told and scratch.exists() is told
        deadline = time.monotonic() + 10
        while handle.group_alive() or scratch.exists():
            assert time.monotonic() < deadline
            handle.poll()
            time.sleep(0.02)
        assert handle.returncode == (3 if told else 126)
    finally:
        handle.terminate(grace_seconds=0)


def test_proxy_mode_never_opens_the_network_without_a_decider(monkeypatch, grant, tmp_path):
    monkeypatch.setattr(sandbox, "_provider", lambda: "/usr/bin/sandbox-exec")
    monkeypatch.setattr(sandbox.sys, "platform", "darwin")
    launched = []
    monkeypatch.setattr(sandbox, "_spawn", lambda argv, cwd, env, **_: launched.append((argv, env)) or "process")
    process, lease = sandbox.launch("true", grant, tmp_path, tmp_path / "cwd")
    argv, env = launched[0]
    assert process == "process" and lease is None
    assert not _network_rules(argv[2], tmp_path) and "trustd" not in argv[2] and "HTTPS_PROXY" not in env


def test_egress_environment_names_the_proxy_for_common_clients():
    env = sandbox.egress_environment(3128)
    for name in ("HTTP_PROXY", "https_proxy", "npm_config_https_proxy"):
        assert env[name] == "http://127.0.0.1:3128"
    assert env["ALL_PROXY"] == "http://127.0.0.1:3128"
    assert env["NO_PROXY"] == "localhost,127.0.0.1,::1"


def test_a_python_http_client_can_be_made_with_the_proxy_settings(monkeypatch):
    for name, value in sandbox.egress_environment(3128).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setitem(sys.modules, "socksio", None)  # as in most projects
    httpx.Client().close()


def test_egress_mode_switch(monkeypatch):
    monkeypatch.setattr(sandbox.sys, "platform", "linux")
    assert sandbox.egress_mode() == "proxy"
    assert sandbox.egress_mode("legacy") == "legacy"
    # Anything unknown is the stricter proxy mode.
    assert sandbox.egress_mode("open") == "proxy"
    monkeypatch.setattr(sandbox.sys, "platform", "win32")
    assert sandbox.egress_mode("proxy") == "legacy"


def test_egress_setting_comes_from_the_user_settings_file(monkeypatch, tmp_path):
    from wright.application.composition.settings import sandbox_egress

    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path))
    monkeypatch.delenv("WRIGHT_SANDBOX_EGRESS", raising=False)
    assert sandbox_egress() == "proxy"
    (tmp_path / "settings.json").write_text('{"sandbox": {"egress": "legacy"}}', encoding="utf-8")
    assert sandbox_egress() == "legacy"
    (tmp_path / "settings.json").write_text("{not json", encoding="utf-8")
    assert sandbox_egress() == "proxy"


def run_bpf(program: bytes, *, arch: int, nr: int, arg0: int = 0) -> int:
    """Interpret the classic-BPF subset the filters use."""
    instructions = [struct.unpack("<HBBI", program[i:i + 8]) for i in range(0, len(program), 8)]
    data = {0: nr, 4: arch, 16: arg0}
    pc = accumulator = 0
    while True:
        code, jt, jf, k = instructions[pc]
        if code == 0x20:
            accumulator = data[k]
            pc += 1
        elif code == 0x15:
            pc += 1 + (jt if accumulator == k else jf)
        elif code == 0x35:
            pc += 1 + (jt if accumulator >= k else jf)
        elif code == 0x06:
            return k
        else:
            raise AssertionError(f"unexpected BPF opcode {code:#x}")


@posix_only
@pytest.mark.parametrize("machine", ["x86_64", "aarch64"])
def test_egress_seccomp_program(monkeypatch, machine):
    monkeypatch.setattr(sandbox.platform, "machine", lambda: machine)
    arch, socket_nr, ptrace, vm_read, vm_write, io_uring = sandbox._SYSCALLS[machine]
    program = sandbox.egress_socket_filter()
    allow, eperm, kill = 0x7FFF0000, 0x00050001, 0x80000000
    assert run_bpf(program, arch=arch, nr=socket_nr, arg0=socket.AF_INET) == allow
    assert run_bpf(program, arch=arch, nr=socket_nr, arg0=socket.AF_INET6) == allow
    for family in (socket.AF_UNIX, 16, 17):  # unix, netlink, packet
        assert run_bpf(program, arch=arch, nr=socket_nr, arg0=family) == eperm
    for blocked in (ptrace, vm_read, vm_write, io_uring):
        assert run_bpf(program, arch=arch, nr=blocked) == eperm
    assert run_bpf(program, arch=arch, nr=0) == allow
    assert run_bpf(program, arch=0x40000003, nr=socket_nr) == kill
    assert run_bpf(program, arch=arch, nr=0x40000000 + socket_nr) == kill
    # The offline filter still refuses every new socket.
    offline = sandbox.offline_socket_filter()
    assert run_bpf(offline, arch=arch, nr=socket_nr, arg0=socket.AF_INET) == eperm


def test_launcher_is_self_contained():
    source = Path(sandbox.__file__).with_name("sandbox_launcher.py").read_text()
    imports = {alias.name.split(".")[0] for node in ast.walk(ast.parse(source))
               if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
    assert imports <= {"ctypes", "os", "select", "signal", "socket", "sys", "threading"}


def test_linux_launcher_gets_the_host_sockets_it_relays(monkeypatch, grant, tmp_path):
    monkeypatch.setattr(sandbox, "_provider", lambda: "/usr/bin/bwrap")
    egress = (tmp_path / "proxy.sock", tmp_path / "filter.bpf", tmp_path / "launcher.py")
    argv = sandbox.linux_argv("true", grant, tmp_path, tmp_path / "cwd", egress=egress, listeners=((5173, 9),))
    assert argv[argv.index(str(egress[1])) + 1:][:2] == ["5173=9", "--"]


@pytest.mark.parametrize("options", [{}, {"egress": object(), "egress_setting": "legacy"}])
def test_a_port_is_never_opened_where_the_proxy_does_not_confine_the_command(monkeypatch, grant, tmp_path, options):
    from dataclasses import replace

    monkeypatch.setattr(sandbox, "_spawn", lambda *_args, **_options: pytest.fail("started"))
    with pytest.raises(sandbox.SandboxUnavailable, match="Listening on a port"):
        sandbox.launch("true", replace(grant, listen_ports=(5173,)), tmp_path, tmp_path / "cwd", **options)


@posix_only
def test_the_launcher_tunnels_to_a_server_of_the_session_and_to_no_other_port(tmp_path):
    """The Linux relay, end to end but for the namespace: launcher function, proxy and decider."""
    import tempfile
    import threading

    from wright.infrastructure.runtime import sandbox_launcher
    from wright.infrastructure.runtime.egress_proxy import open_unix_lease

    class Nobody:
        def decide(self, host, port, *, private):
            return False

        still_allowed = decide

    def greet(server):
        client, _ = server.accept()
        client.sendall(b"hello")
        client.close()

    with socket.create_server(("127.0.0.1", 0)) as own, socket.create_server(("127.0.0.1", 0)) as other, \
            tempfile.TemporaryDirectory(dir="/tmp") as folder:
        threading.Thread(target=greet, args=(own,), daemon=True).start()
        ports = [server.getsockname()[1] for server in (own, other)]
        lease = open_unix_lease(sandbox._OwnServers(Nobody(), frozenset(ports[:1])), Path(folder) / "proxy.sock")
        try:
            tunnel = sandbox_launcher._to_host((str(Path(folder) / "proxy.sock"), ports[0]))
            tunnel.settimeout(5)
            assert tunnel.recv(16) == b"hello"
            tunnel.close()
            with pytest.raises(OSError, match="refused"):
                sandbox_launcher._to_host((str(Path(folder) / "proxy.sock"), ports[1]))
        finally:
            lease.close()
