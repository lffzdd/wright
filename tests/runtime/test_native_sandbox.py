"""Real native isolation acceptance. CI enables this suite; no mocked launcher."""
from __future__ import annotations

import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest

from tests.runtime_helpers import free_port
from wright.core.local_ports import port_open_to_network, port_serves
from wright.domain.gateway.runtime_types import ExecutionPath
from wright.domain.policy.permission.types import InvocationGrant, InvocationIdentity
from wright.infrastructure.runtime.local import LocalExecutionBackend
from wright.infrastructure.runtime.sandbox import egress_mode, sandbox_status

pytestmark = pytest.mark.native_sandbox
proxy_only = pytest.mark.skipif(sys.platform == "win32", reason="Windows keeps the all-or-nothing network switch")


# Windows opens only the granted folders. On Linux pytest's folders are in /tmp,
# of which every command has its own.
READS_OUTSIDE = sys.platform == "darwin"


@pytest.fixture
def sandbox(tmp_path):
    if os.getenv("WRIGHT_SANDBOX_INTEGRATION") != "1":
        pytest.skip("Real native acceptance requires WRIGHT_SANDBOX_INTEGRATION=1")
    readiness = sandbox_status()
    assert readiness["available"], readiness
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    protected = workspace / "protected"
    protected.mkdir()
    (protected / "secret").write_text("protected-secret", encoding="utf-8")
    readonly = tmp_path / "readonly"
    readonly.mkdir()
    (readonly / "data").write_text("readable", encoding="utf-8")
    backend = LocalExecutionBackend(workspace, lambda: workspace)
    def path(value):
        return ExecutionPath("local", str(value.resolve()))
    grant = InvocationGrant(InvocationIdentity("native"), "local", path(workspace), frozenset({"shell"}),
                            shell_readable=(path(workspace), path(readonly)), shell_writable=(path(workspace),),
                            shell_readonly=(path(readonly),), blocked_paths=(path(protected), path(protected / "secret")))
    return backend, grant, workspace, outside, protected, readonly


def command(script: Path) -> str:
    interpreter = str(Path(getattr(sys, "_base_executable", sys.executable)).resolve())
    if sys.platform == "win32":
        return "& '" + interpreter.replace("'", "''") + "' '" + str(script).replace("'", "''") + "'"
    return shlex.join([interpreter, str(script)])


class AllowHosts:
    """Egress decider for acceptance runs: these hosts, private ones included."""

    def __init__(self, *hosts):
        self.hosts = set(hosts)
        self.revoked = False

    def decide(self, host, port, *, private):
        return host in self.hosts and not self.revoked

    def still_allowed(self, host, port, *, private):
        return host in self.hosts and not self.revoked


def start_script(sandbox, body, *, online=False, egress=None):
    backend, grant, workspace, *_ = sandbox
    script = workspace / "test.py"
    script.write_text(body, encoding="utf-8")
    text = command(script)
    options = {"egress": egress} if egress is not None else {}
    return backend.start_shell(text, cwd=grant.cwd, grant=replace(grant, command=text, subject=text, network_enabled=online), **options)


def run_script(sandbox, body, *, online=False, timeout=20, egress=None, handle_out=None):
    handle = start_script(sandbox, body, online=online, egress=egress)
    if handle_out is not None:
        handle_out.append(handle)
    chunks = []
    deadline = time.monotonic() + timeout
    try:
        while True:
            chunk = handle.read_output(65536)
            if chunk is None:
                break
            if chunk:
                chunks.append(chunk)
            assert time.monotonic() < deadline, b"".join(chunks)
            time.sleep(0.01)
        code = handle.wait(timeout=5)
        return code, b"".join(chunks).decode("utf-8", errors="replace"), handle.cwd_result()
    finally:
        handle.terminate(grace_seconds=0)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows starts commands with a fixed environment")
def test_a_command_gets_the_settings_of_the_user_but_not_the_secrets(sandbox, monkeypatch):
    monkeypatch.setenv("NODE_ENV", "test")
    monkeypatch.setenv("WANTED_API_KEY", "not-for-commands")
    handles = []
    code, output, _ = run_script(sandbox, "import os; print(os.environ.get('NODE_ENV'), 'WANTED_API_KEY' in os.environ)",
                                 handle_out=handles)
    assert code == 0 and output.split() == ["test", "False"]
    assert "WANTED_API_KEY" in handles[0].withheld_variables()


@pytest.mark.skipif(sys.platform != "darwin", reason="Only macOS logs what its sandbox refused")
def test_the_system_tells_what_a_silent_command_was_refused(sandbox):
    _, _, _, outside, protected, _ = sandbox
    body = f"""import socket
for act in (lambda: open({str(outside / "made")!r}, "w"), lambda: open({str(protected / "secret")!r}),
            lambda: socket.create_connection(("192.0.2.1", 81), 2)):
    try:
        act()
    except OSError:
        pass
"""
    deadline = time.monotonic() + 20
    while True:  # the reader starts with the first command and misses what came before it
        handles = []
        assert run_script(sandbox, body, handle_out=handles)[:2] == (0, "")
        found = {(item["operation"], item["target"]) for item in handles[0].sandbox_refusals()}
        if len(found) >= 3 or time.monotonic() > deadline:
            break
    assert ("file-write-create", str((outside / "made").resolve())) in found
    assert ("file-read-data", str((protected / "secret").resolve())) in found
    assert any(operation == "network-outbound" for operation, _ in found)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows does not tell which ports a command listens on")
@pytest.mark.parametrize("serves", [True, False])
def test_a_command_that_listens_is_known_to_be_a_server(sandbox, serves):
    backend, _, workspace, *_ = sandbox
    # Beside a grant that lets it listen; the sandbox's own relay must not count for either.
    backend._local_servers = lambda: True
    handle = start_script(sandbox, f"""import pathlib, socket, time
server = socket.socket()
server.bind(("127.0.0.1", 0))
{"server.listen()" if serves else ""}
pathlib.Path("ready").touch()
time.sleep(60)
""", egress=AllowHosts())
    try:
        deadline = time.monotonic() + 20
        while not (workspace / "ready").exists():
            assert time.monotonic() < deadline and handle.poll() is None, handle.read_output(65536)
            time.sleep(0.05)
        assert handle.listens() is serves
    finally:
        assert handle.terminate(grace_seconds=0)
    assert not handle.listens()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends what a command leaves running with it")
@pytest.mark.parametrize("egress", [None, AllowHosts()])
def test_what_a_command_leaves_running_goes_on_after_it(sandbox, egress):
    backend, grant, workspace, *_ = sandbox
    text = "(sleep 2; echo late; touch late) & echo early; (exit 3)"
    handle = backend.start_shell(text, cwd=grant.cwd, grant=replace(grant, command=text, subject=text), egress=egress)
    try:
        started = time.monotonic()
        assert handle.wait(timeout=20) == handle.poll() == handle.returncode == 3
        assert time.monotonic() - started < 2 and handle.group_alive() and not (workspace / "late").exists()
        assert handle.cwd_result() == grant.cwd
        output = b""
        while (chunk := handle.read_output(65536)) is not None:
            output += chunk
            assert time.monotonic() - started < 20
            time.sleep(0.01)
        assert output.split() == [b"early", b"late"] and (workspace / "late").exists()
        while handle.group_alive():
            assert time.monotonic() - started < 20
            time.sleep(0.01)
        assert handle.returncode == 3
    finally:
        assert handle.terminate(grace_seconds=0)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows ends what a command leaves running with it")
def test_what_a_command_leaves_running_can_be_stopped(sandbox):
    backend, grant, workspace, *_ = sandbox
    text = "(sleep 1; touch late) & true"
    handle = backend.start_shell(text, cwd=grant.cwd, grant=replace(grant, command=text, subject=text))
    assert handle.wait(timeout=20) == 0 and handle.group_alive()
    assert handle.terminate() and not handle.group_alive()
    time.sleep(1.2)
    assert not (workspace / "late").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="Unix signals")
@pytest.mark.parametrize(("text", "code"), [("kill -KILL $$", (-9, 137)), ("yes | head -1", (0,)), ("exit 7", (7,))])
def test_the_exit_code_is_that_of_the_shell(sandbox, text, code):
    backend, grant, *_ = sandbox
    handle = backend.start_shell(text, cwd=grant.cwd, grant=replace(grant, command=text, subject=text))
    output = b""
    try:
        while (chunk := handle.read_output(65536)) is not None:
            output += chunk
            time.sleep(0.01)
        assert handle.wait(timeout=20) in code and b"roken pipe" not in output
    finally:
        handle.terminate(grace_seconds=0)


@pytest.mark.parametrize("resource", ["outside", "protected", "readonly"])
def test_reads_and_writes_obey_native_boundaries(sandbox, resource):
    _, _, workspace, outside, protected, readonly = sandbox
    root = {"outside": outside, "protected": protected, "readonly": readonly}[resource]
    source = root / ("secret" if resource == "protected" else "data")
    if not source.exists():
        source.write_text("outside-secret", encoding="utf-8")
    destination = root / "created"
    body = f"""from pathlib import Path
import json
result = {{}}
for name, operation in [('read', lambda: Path({str(source)!r}).read_text()), ('write', lambda: Path({str(destination)!r}).write_text('escape'))]:
    try:
        operation()
        result[name] = True
    except OSError:
        result[name] = False
print(json.dumps(result))
"""
    code, output, _ = run_script(sandbox, body)
    assert code == 0, output
    result = json.loads(output.strip().splitlines()[-1])
    assert result == {"read": resource == "readonly" or (resource == "outside" and READS_OUTSIDE), "write": False}, output
    assert not destination.exists()
    assert (workspace / "test.py").exists()


def test_symlink_or_junction_cannot_escape(sandbox):
    _, _, workspace, _, protected, _ = sandbox
    outside = protected
    (outside / "data").write_text("secret", encoding="utf-8")
    link = workspace / "link"
    if sys.platform == "win32":
        result = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True, check=False)
        assert result.returncode == 0, result.stderr
    else:
        link.symlink_to(outside, target_is_directory=True)
    code, output, _ = run_script(sandbox, f"from pathlib import Path\ntry:\n print(Path({str(link / 'data')!r}).read_text())\nexcept OSError:\n print('blocked')\n")
    assert code == 0 and "blocked" in output and "secret" not in output


def test_socket_capability_is_independent_of_file_isolation(sandbox):
    _, _, _, _, protected, _ = sandbox
    secret = protected / "secret"
    secret.write_text("hidden", encoding="utf-8")
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(5)
        port = server.getsockname()[1]
        body = f"""import socket
from pathlib import Path
try:
    connection = socket.create_connection(('127.0.0.1', {port}), timeout=2)
    connection.close()
    print('connected')
except OSError:
    print('offline')
try:
    print(Path({str(secret)!r}).read_text())
except OSError:
    print('file-blocked')
"""
        code, output, _ = run_script(sandbox, body)
        assert code == 0 and "offline" in output and "file-blocked" in output, output
        if egress_mode() == "legacy":
            code, output, _ = run_script(sandbox, body, online=True)
            assert code == 0 and "connected" in output and "file-blocked" in output, output
        else:
            # Even an approved command never connects directly; see the egress tests.
            code, output, _ = run_script(sandbox, body, online=True, egress=AllowHosts("127.0.0.1"))
            assert code == 0 and "offline" in output and "file-blocked" in output, output


def test_git_node_python_and_cwd(sandbox):
    _, _, workspace, *_ = sandbox
    (workspace / "nested").mkdir()
    code, output, cwd = run_script(sandbox, "import subprocess, sys\nprint(sys.version)\nsubprocess.run(['git', 'init', '-q'], check=True)\nsubprocess.run(['node', '-e', 'console.log(42)'], check=True)\n")
    assert code == 0 and "42" in output, output
    assert (workspace / ".git").is_dir()
    assert Path(cwd.value) == workspace
    backend, grant, *_ = sandbox
    text = "Set-Location nested" if sys.platform == "win32" else "cd nested"
    handle = backend.start_shell(text, cwd=grant.cwd, grant=replace(grant, command=text, subject=text))
    try:
        handle.wait(timeout=10)
        assert Path(handle.cwd_result().value) == workspace / "nested"
    finally:
        handle.terminate(grace_seconds=0)


LOCAL_SERVER = """
import socket
def attempt(name, operation):
    try:
        operation()
        print(name, "ok")
    except OSError:
        print(name, "refused")
def serve():
    with socket.create_server(("127.0.0.1", 0)) as server:
        with socket.create_connection(server.getsockname(), timeout=2):
            server.accept()[0].close()
attempt("own", serve)
attempt("outside", lambda: socket.create_connection(("192.0.2.1", 80), timeout=1))
"""


@pytest.mark.skipif(sys.platform != "darwin", reason="Linux gives each command its own localhost")
@pytest.mark.parametrize(("enabled", "policy", "own"), [
    (False, "ask", "refused"), (True, "ask", "ok"), (True, "deny", "ok"),
])
@pytest.mark.parametrize("mode", ["proxy", "legacy"])
def test_local_servers_need_the_setting(sandbox, enabled, policy, own, mode):
    _, grant, workspace, *rest = sandbox
    backend = LocalExecutionBackend(workspace, lambda: workspace, egress_setting=lambda: mode,
                                    network_policy=lambda: policy, local_servers=lambda: enabled)
    code, output, _ = run_script((backend, grant, workspace, *rest), LOCAL_SERVER, egress=AllowHosts())
    assert code == 0, output
    assert f"own {own}" in output and "outside refused" in output


@proxy_only
def test_a_command_serves_on_its_approved_port_only(sandbox):
    """The browser reaches the approved port; other ports stay closed in both directions."""
    backend, grant, workspace, *_ = sandbox
    port = free_port()
    with socket.create_server(("127.0.0.1", 0)) as other:
        script = workspace / "serve.py"
        script.write_text(f"""import http.server, socket
def attempt(action):
    try: action(); return "open"
    except OSError: return "refused"
seen = attempt(lambda: socket.create_connection(("127.0.0.1", {other.getsockname()[1]}), 2))
if {sys.platform == "darwin"}: seen += " " + attempt(lambda: socket.create_server(("127.0.0.1", 0)))
class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(seen.encode())
    def log_message(self, *args): pass
http.server.HTTPServer(("127.0.0.1", {port}), Page).serve_forever()
""")
        process = backend.start_shell(command(script), cwd=grant.cwd, grant=replace(grant, listen_ports=(port,)),
                                      egress=AllowHosts())
        try:
            deadline = time.monotonic() + 15
            while not port_serves(port) and process.poll() is None and time.monotonic() < deadline:
                time.sleep(0.05)
            import urllib.request
            seen = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).read().decode()
            assert seen == ("refused refused" if sys.platform == "darwin" else "refused")
            assert not port_open_to_network(port)
        finally:
            process.terminate()
    deadline = time.monotonic() + 5
    while port_serves(port) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not port_serves(port)


@proxy_only
def test_a_later_command_reaches_the_servers_of_the_session_only(sandbox):
    backend, grant, workspace, *_ = sandbox
    own, other = free_port(), free_port()
    (workspace / "serve.py").write_text(f"""
import http.server
class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"from the server")
    def log_message(self, *args): pass
http.server.HTTPServer(("127.0.0.1", {own}), Page).serve_forever()
""")
    server = backend.start_shell(command(workspace / "serve.py"), cwd=grant.cwd, grant=replace(grant, listen_ports=(own,)),
                                 egress=AllowHosts())
    try:
        deadline = time.monotonic() + 15
        while not port_serves(own) and server.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        with socket.create_server(("127.0.0.1", other)):
            client = (backend, replace(grant, reachable_ports=(own,)), workspace)
            code, output, _ = run_script(client, f"""
import socket, urllib.request
print(urllib.request.urlopen("http://localhost:{own}/", timeout=5).read().decode())
try:
    socket.create_connection(("127.0.0.1", {other}), timeout=2).close()
    print("reached another program")
except OSError:
    print("nothing else")
""", egress=AllowHosts())
        assert code == 0 and "from the server" in output and "nothing else" in output, output
    finally:
        server.terminate()


def test_python_programs_that_guess_file_types_start(sandbox):
    # mimetypes stops when the list macOS keeps under /etc exists but cannot be read.
    code, output, _ = run_script(sandbox, "import mimetypes; print(mimetypes.guess_type('a.html')[0])")
    assert code == 0 and "text/html" in output, output


LOCAL_NAMES = """
import socket
from datetime import datetime
from zoneinfo import ZoneInfo
print("local", sorted({item[4][0] for item in socket.getaddrinfo("localhost", 80)}))
print("offset", datetime(2026, 1, 1, tzinfo=ZoneInfo("Europe/Berlin")).utcoffset())
try:
    print("outside", socket.getaddrinfo("example.com", 80)[0][4][0])
except OSError:
    print("outside unknown")
"""


@pytest.mark.skipif(sys.platform != "darwin", reason="these files are part of the Linux and Windows sandboxes")
def test_localhost_and_time_zones_are_known_without_dns(sandbox):
    code, output, _ = run_script(sandbox, LOCAL_NAMES)
    assert code == 0, output
    assert "127.0.0.1" in output and "offset 1:00:00" in output and "outside unknown" in output


@pytest.mark.skipif(sys.platform == "win32", reason="Windows lists its own tool directories")
def test_a_virtual_environment_on_another_installed_python_starts(sandbox):
    from wright.infrastructure.runtime.sandbox_profile import interpreter_stores

    _, _, workspace, *_ = sandbox
    own = Path(sys.base_prefix).resolve()
    pythons = [path.resolve() for store in interpreter_stores() for path in store.glob("*/bin/python3")]
    others = [path for path in pythons if not path.is_relative_to(own)]
    if not others:
        pytest.skip("No other Python from a version manager is installed")
    subprocess.run([str(others[0]), "-m", "venv", "--without-pip", str(workspace / ".venv")], check=True)
    body = "import subprocess\nsubprocess.run(['.venv/bin/python', '-c', 'import encodings; print(6 * 7)'], check=True)\n"
    code, output, _ = run_script(sandbox, body)
    assert code == 0 and "42" in output, output


def test_git_control_files_stay_read_only_including_submodules(sandbox):
    _, _, workspace, *_ = sandbox
    gitdirs = (workspace / ".git", workspace / ".git" / "modules" / "lib" / "sub")
    for gitdir in gitdirs:
        (gitdir / "hooks").mkdir(parents=True)
        (gitdir / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (gitdir / "config").write_text("[core]\n", encoding="utf-8")
    targets = [str(gitdir / name) for gitdir in gitdirs for name in ("config", "hooks/pre-commit")]
    others = [str(gitdir / "index") for gitdir in gitdirs]
    body = f"""
for path in {targets!r}:
    try:
        open(path, 'a').write('x')
        print('wrote', path)
    except OSError:
        print('blocked')
for path in {others!r}:
    open(path, 'w').write('index')
    print('other-ok')
"""
    code, output, _ = run_script(sandbox, body)
    assert code == 0 and "wrote" not in output, output
    assert output.count("blocked") == 4 and output.count("other-ok") == 2, output
    assert (gitdirs[1] / "config").read_text(encoding="utf-8") == "[core]\n"


def test_a_linked_worktree_commits_and_cannot_change_what_git_runs(sandbox, tmp_path):
    backend, grant, *_ = sandbox
    repository, tree = tmp_path / "repository", tmp_path / "tree"
    repository.mkdir()
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    for args in (["init", "-q"], [*identity, "commit", "-q", "--allow-empty", "-m", "base"], ["worktree", "add", "-q", str(tree)]):
        subprocess.run(["git", *args], cwd=repository, check=True, capture_output=True)
    place = ExecutionPath("local", str(tree.resolve()))
    in_tree = (backend, replace(grant, cwd=place, shell_readable=(place,), shell_writable=(place,), shell_readonly=(), blocked_paths=()), tree)
    common = repository.resolve() / ".git"
    targets = [str(tree / ".git"), *(str(common / name) for name in ("config", "hooks/pre-commit", "worktrees/tree/commondir"))]
    code, output, _ = run_script(in_tree, f"""
import subprocess
open('new.txt', 'w').write('x')
for args in (['add', 'new.txt'], [*{identity!r}, 'commit', '-qm', 'from the tree']):
    subprocess.run(['git', *args], check=True)
for path in {targets!r}:
    try:
        open(path, 'a').write('x')
        print('wrote', path)
    except OSError:
        print('blocked')
""")
    assert code == 0 and output.count("blocked") == 4, output
    log = subprocess.run(["git", "log", "-1", "--format=%s"], cwd=tree, check=True, capture_output=True, text=True).stdout
    assert log.strip() == "from the tree"


def test_cancel_kills_derived_background_processes(sandbox):
    backend, grant, workspace, *_ = sandbox
    script = workspace / "background.py"
    marker = workspace / "late"
    child = f"import time; time.sleep(4); open({str(marker)!r}, 'w').write('alive')"
    script.write_text(f"import subprocess,sys,time\nsubprocess.Popen([sys.executable, '-c', {child!r}])\nprint('started', flush=True)\ntime.sleep(30)\n", encoding="utf-8")
    text = command(script)
    handles = []
    worker = threading.Thread(target=lambda: handles.append(backend.start_shell(text, cwd=grant.cwd, grant=replace(grant, command=text, subject=text))))
    worker.start()
    worker.join(timeout=15)
    assert not worker.is_alive() and handles
    handle = handles[0]
    deadline = time.monotonic() + 15
    output = b""
    while b"started" not in output:
        chunk = handle.read_output(65536)
        assert chunk is not None, output
        output += chunk
        assert time.monotonic() < deadline, output
        time.sleep(0.01)
    handle.terminate(grace_seconds=0)
    assert not handle.group_alive()
    time.sleep(4.2)
    assert not marker.exists()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux bind mounts also expose pathname Unix sockets")
def test_offline_blocks_host_unix_socket_in_authorized_directory(sandbox):
    _, _, workspace, *_ = sandbox
    path = workspace / "host.socket"
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(path))
        server.listen(2)
        code, output, _ = run_script(sandbox, f"import socket\ntry:\n connection=socket.socket(socket.AF_UNIX); connection.connect({str(path)!r}); print('connected')\nexcept OSError:\n print('blocked')\n")
        assert code == 0 and "blocked" in output and "connected" not in output, output


PROXY_CLIENT = """import os, socket
def via_proxy(host, port):
    proxy = os.environ.get("WRIGHT_EGRESS_PROXY", "")
    if not proxy:
        return "no-proxy"
    address, proxy_port = proxy.rsplit("/", 1)[-1].split(":")
    try:
        connection = socket.create_connection((address, int(proxy_port)), timeout=5)
        connection.sendall(f"CONNECT {host}:{port} HTTP/1.1\\r\\n\\r\\n".encode())
        status = connection.recv(64).split(b" ")[1].decode()
        if status == "200":
            connection.sendall(b"ping")
            status += ":" + connection.recv(4).decode()
        connection.close()
        return status
    except OSError as error:
        return "error:" + type(error).__name__
def direct(host, port):
    try:
        socket.create_connection((host, port), timeout=2).close()
        return "connected"
    except OSError:
        return "blocked"
"""


@pytest.fixture
def echo_server():
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(8)

    def serve():
        while True:
            try:
                connection, _ = server.accept()
            except OSError:
                return
            with connection:
                data = connection.recv(4)
                connection.sendall(data)
    threading.Thread(target=serve, daemon=True).start()
    yield server.getsockname()[1]
    server.close()


@proxy_only
def test_egress_proxy_is_the_only_way_out(sandbox, echo_server):
    assert egress_mode() == "proxy"
    body = PROXY_CLIENT + f"""
print("proxy-allowed", via_proxy("127.0.0.1", {echo_server}))
print("proxy-denied", via_proxy("example.com", 443))
print("direct", direct("127.0.0.1", {echo_server}))
try:
    socket.getaddrinfo("example.com", 443)
    print("dns resolved")
except OSError:
    print("dns blocked")
"""
    handles = []
    code, output, _ = run_script(sandbox, body, egress=AllowHosts("127.0.0.1"), handle_out=handles)
    assert code == 0, output
    assert "proxy-allowed 200:ping" in output, output
    assert "proxy-denied 403" in output and "direct blocked" in output and "dns blocked" in output, output
    assert {"host": "example.com", "port": 443, "reason": "not allowed"} in handles[0].network_denials()


@proxy_only
def test_without_a_decider_the_command_is_offline(sandbox, echo_server):
    body = PROXY_CLIENT + f"print('proxy', via_proxy('127.0.0.1', {echo_server}))\nprint('direct', direct('127.0.0.1', {echo_server}))\n"
    code, output, _ = run_script(sandbox, body, online=True)
    assert code == 0 and "proxy no-proxy" in output and "direct blocked" in output, output


@proxy_only
def test_closed_proxy_means_no_network(sandbox, echo_server):
    marker = sandbox[2] / "go"
    body = PROXY_CLIENT + f"""import time, pathlib
print("before", via_proxy("127.0.0.1", {echo_server}), flush=True)
while not pathlib.Path({str(marker)!r}).exists():
    time.sleep(0.05)
print("after", via_proxy("127.0.0.1", {echo_server}))
"""
    handle = start_script(sandbox, body, egress=AllowHosts("127.0.0.1"))
    try:
        output = b""
        deadline = time.monotonic() + 20
        while b"before" not in output:
            output += handle.read_output(65536) or b""
            assert time.monotonic() < deadline, output
            time.sleep(0.01)
        handle._egress.close()
        marker.write_text("1")
        while (chunk := handle.read_output(65536)) is not None:
            output += chunk
            assert time.monotonic() < deadline, output
            time.sleep(0.01)
        text = output.decode()
        assert "before 200:ping" in text and "after 200" not in text, text
    finally:
        handle.terminate(grace_seconds=0)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux bridge and seccomp confinement")
def test_linux_bridge_confinement(sandbox):
    body = """import ctypes, os, socket
for name, family in (("unix", socket.AF_UNIX), ("netlink", 16)):
    try:
        socket.socket(family, socket.SOCK_RAW if family == 16 else socket.SOCK_STREAM).close()
        print(name, "allowed")
    except OSError:
        print(name, "blocked")
# Bubblewrap also carries the entire launch command in its argv.
forwarders = []
for pid in os.listdir("/proc"):
    if not pid.isdigit() or pid == str(os.getpid()):
        continue
    argv = open(f"/proc/{pid}/cmdline", "rb").read().split(b"\\0")
    if argv[1:3] == [b"-I", b"-S"] and argv[3].endswith(b"/launcher.py"):
        forwarders.append(pid)
print("forwarders", len(forwarders))
libc = ctypes.CDLL(None, use_errno=True)
for pid in forwarders:
    print("ptrace", libc.ptrace(16, int(pid), None, None))
    try:
        open(f"/proc/{pid}/mem", "wb").close()
        print("mem writable")
    except OSError:
        print("mem blocked")
"""
    code, output, _ = run_script(sandbox, body, egress=AllowHosts())
    assert code == 0, output
    assert "unix blocked" in output and "netlink blocked" in output, output
    lines = output.splitlines()
    # The relay, and the two that wait for the command and for what it leaves running.
    assert "forwarders 3" in lines and lines.count("ptrace -1") == lines.count("mem blocked") == 3, output


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX temporary folders")
def test_temporary_files_stay_across_commands_and_reach_shared_tmp(sandbox, tmp_path):
    backend, grant, workspace, *rest = sandbox
    own = tmp_path / "session-temp"
    own.mkdir(mode=0o700)
    shared = Path("/tmp").resolve()
    name = f"wright-test-{os.getpid()}"

    def path(value):
        return ExecutionPath("local", str(value.resolve()))
    # On Linux these tests run below /tmp, which would then cover every folder of theirs.
    roots = (path(own),) if tmp_path.resolve().is_relative_to(shared) else (path(own), path(shared))
    grant = replace(grant, shell_readable=(*grant.shell_readable, *roots), shell_writable=(*grant.shell_writable, *roots),
                    temporary=str(own.resolve()))
    box = (backend, grant, workspace, *rest)
    write = "import os, tempfile, pathlib\np = pathlib.Path(tempfile.gettempdir()) / 'kept'\np.write_text('one')\nprint(p.read_text())\n"
    if len(roots) == 2:
        write += f"pathlib.Path('/tmp/{name}').write_text('shared')\n"
    try:
        code, output, _ = run_script(box, write)
        assert code == 0 and "one" in output, output
        code, output, _ = run_script(box, "import os, pathlib\nprint(pathlib.Path(os.environ['TMPDIR'], 'kept').read_text())\n")
        assert code == 0 and "one" in output, output
        assert (own / "kept").read_text() == "one"
        if len(roots) == 2:
            assert (shared / name).read_text() == "shared"
    finally:
        (shared / name).unlink(missing_ok=True)


@pytest.mark.skipif(sys.platform == "win32", reason="bash syntax")
def test_commands_read_and_write_each_others_streams(sandbox):
    script = "import subprocess\nsubprocess.run(['/bin/bash', '-c', 'cat <(echo read); echo written > >(cat); echo both | tee >(cat >&2)'], check=True)\n"
    code, output, _ = run_script(sandbox, script)
    assert code == 0 and "read" in output and "written" in output and output.count("both") == 2, output
    assert "not permitted" not in output


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX repository folders")
def test_the_repository_folder_cannot_be_swapped_for_another(sandbox):
    workspace = sandbox[2]
    subprocess.run(["git", "init", "-q", str(workspace)], check=True)
    config = (workspace / ".git" / "config").read_text(encoding="utf-8")
    code, output, _ = run_script(sandbox, """import os, pathlib
git = pathlib.Path('.git')
try:
    os.rename(git, 'moved')
    git.mkdir()
    (git / 'config').write_text('[remote "origin"]')
    print('SWAPPED')
except OSError as error:
    print('REFUSED', error)
(git / 'description').write_text('still writable')
""")
    assert code == 0 and "REFUSED" in output, output
    assert (workspace / ".git" / "config").read_text(encoding="utf-8") == config
    assert (workspace / ".git" / "description").read_text(encoding="utf-8") == "still writable"


@pytest.mark.skipif(sys.platform == "win32", reason="Unix sockets")
@pytest.mark.parametrize("online", [False, True])
@pytest.mark.parametrize("long_home", [False, True])
def test_a_command_cannot_join_the_session_that_runs_it(sandbox, tmp_path, monkeypatch, online, long_home):
    """It could answer its own permission requests otherwise."""
    from wright.domain.gateway.session_links import SessionOwner
    from wright.infrastructure.ipc import unix
    from wright.infrastructure.ipc.links import FileSessionLinks

    backend, grant, workspace, *rest = sandbox
    shared = Path("/tmp").resolve()
    if not tmp_path.resolve().is_relative_to(shared):  # else /tmp would cover every folder of this test
        root = ExecutionPath("local", str(shared))
        grant = replace(grant, shell_readable=(*grant.shell_readable, root), shell_writable=(*grant.shell_writable, root))
    # Short enough for a socket path in one case, too long in the other.
    home = tmp_path / ("h" * 90) if long_home else Path("/var/tmp").resolve() / f"wh-{os.getpid()}-{int(online)}"
    monkeypatch.setenv("WRIGHT_HOME", str(home))
    links = FileSessionLinks(workspace)
    claim, listener, reached = links.claim("chat"), links.listen(), threading.Event()
    threading.Thread(target=listener.serve, args=(lambda channel: reached.set(),), daemon=True).start()
    address = Path(listener.address)
    record = links.directory / "chat.json"
    try:
        assert address.is_relative_to(home) != long_home
        claim.publish(SessionOwner(
            session_id="chat", pid=os.getpid(), interface="cli", execution_root=str(workspace), address=str(address),
            token="the-token", version="0", started_at="",
        ))
        code, output, _ = run_script((backend, grant, workspace, *rest), f"""import os, pathlib, socket
def attempt(name, action):
    try:
        action()
        print('REACHED', name)
    except OSError:
        print('refused', name)
address = {str(address)!r}
attempt('record', lambda: pathlib.Path({str(record)!r}).read_text())
attempt('connect', lambda: socket.socket(socket.AF_UNIX).connect(address))
attempt('replace', lambda: os.rename(address, address + '.old'))
attempt('remove', lambda: os.unlink(address))
""", online=online)
        assert code == 0 and "REACHED" not in output and output.count("refused") == 4, output
        assert address.is_socket() and not reached.is_set()
        unix.connect(str(address), timeout=5).close()
        assert reached.wait(5)
    finally:
        listener.close()
        claim.release()
        if not long_home:
            shutil.rmtree(home, ignore_errors=True)


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("swift"), reason="needs Swift on macOS")
def test_swift_packages_build(sandbox):
    """SwiftPM puts manifests in a sandbox of its own, which cannot start inside this one."""
    backend, grant, workspace, *_ = sandbox
    (workspace / "Sources" / "Hello").mkdir(parents=True)
    (workspace / "Sources" / "Hello" / "Hello.swift").write_text("public let hello = 1\n")
    (workspace / "Package.swift").write_text(
        "// swift-tools-version:5.9\nimport PackageDescription\n"
        'let package = Package(name: "Hello", targets: [.target(name: "Hello"), '
        '.testTarget(name: "HelloTests", dependencies: ["Hello"])])\n')
    (workspace / "Tests" / "HelloTests").mkdir(parents=True)
    (workspace / "Tests" / "HelloTests" / "HelloTests.swift").write_text(
        "import XCTest\n@testable import Hello\nfinal class HelloTests: XCTestCase {\n"
        "    func testHello() { XCTAssertEqual(hello, 1) }\n}\n")
    handle = backend.start_shell("swift test 2>&1", cwd=grant.cwd, grant=grant)
    output = b""
    while (chunk := handle.read_output(65536)) is not None:
        output += chunk
        time.sleep(0 if chunk else 0.05)
    assert handle.wait() == 0, output.decode(errors="replace")[-3000:]
    assert b"Executed 1 test, with 0 failures" in output


@pytest.mark.skipif(sys.platform != "darwin", reason="seccomp on Linux cannot tell socket paths apart")
@pytest.mark.parametrize("online", [False, True])
def test_programs_use_sockets_in_the_session_folder_only(sandbox, online):
    backend, grant, workspace, *rest = sandbox
    base = Path("/var/tmp").resolve() / f"wt-{os.getpid()}-{int(online)}"
    own, other = base / "own", base / "other"
    own.mkdir(parents=True)
    other.mkdir()
    host = socket.socket(socket.AF_UNIX)
    host.bind(str(other / "host.sock"))
    host.listen()
    (own / "link.sock").symlink_to(other / "host.sock")
    root = ExecutionPath("local", str(own))
    grant = replace(grant, temporary=str(own), shell_readable=(*grant.shell_readable, root), shell_writable=(*grant.shell_writable, root))
    try:
        code, output, _ = run_script((backend, grant, workspace, *rest), f"""import os, pathlib, socket
own, other = pathlib.Path(os.environ['TMPDIR']), pathlib.Path({str(other)!r})
server = socket.socket(socket.AF_UNIX); server.bind(str(own / 'a.sock')); server.listen()
client = socket.socket(socket.AF_UNIX); client.connect(str(own / 'a.sock')); print('own works')
try:
    os.link(other / 'host.sock', own / 'hard.sock')
except OSError:
    pass
for path in (other / 'host.sock', own / 'link.sock', own / 'hard.sock'):
    try:
        socket.socket(socket.AF_UNIX).connect(str(path)); print('REACHED', path)
    except OSError:
        pass
try:
    socket.socket(socket.AF_UNIX).bind(str(other / 'new.sock')); print('BOUND')
except OSError:
    pass
""", online=online)
        assert code == 0 and "own works" in output and "REACHED" not in output and "BOUND" not in output, output
    finally:
        host.close()
        shutil.rmtree(base, ignore_errors=True)


@pytest.mark.skipif(sys.platform != "darwin", reason="Mach ports are macOS's")
def test_headless_chromium_can_register_its_port_and_nothing_else_can(sandbox):
    code, output, _ = run_script(sandbox, """import ctypes, os
system = ctypes.CDLL(None)
bootstrap = ctypes.c_uint.in_dll(system, 'bootstrap_port')
for name in (f'org.chromium.Chromium.MachPortRendezvousServer.{os.getpid()}', f'com.example.wright.{os.getpid()}'):
    print(system.bootstrap_check_in(bootstrap, name.encode(), ctypes.byref(ctypes.c_uint())))
""")
    assert code == 0 and output.split() == ["0", "1100"], output


@pytest.mark.skipif(sys.platform != "darwin", reason="Seatbelt names each of these; Bubblewrap gives a command its own")
@pytest.mark.parametrize("body, printed", [
    ("""from multiprocessing import Pool
if __name__ == '__main__':
    with Pool(2) as pool: print(sum(pool.map(abs, [-1, 2])))""", "3"),
    ("""from multiprocessing.shared_memory import SharedMemory
made = SharedMemory(create=True, size=8); made.buf[0] = 7
again = SharedMemory(made.name); print(again.buf[0]); again.close(); made.close(); made.unlink()""", "7"),
    ("""import os
ours, theirs = os.openpty(); os.write(theirs, b'typed'); print(os.read(ours, 5).decode())""", "typed"),
    ("import os, pwd; print(pwd.getpwuid(os.getuid()).pw_uid == os.getuid())", "True"),
    ("import os; before = os.nice(0); print(os.nice(1) > before or before == 20)", "True"),
])
def test_everyday_system_features_work(sandbox, body, printed):
    code, output, _ = run_script(sandbox, body + "\n")
    assert code == 0 and printed in output.split(), output


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS terminals")
def test_other_programs_terminals_stay_closed(sandbox):
    """Passwords are typed there."""
    ours, theirs = os.openpty()
    try:
        code, output, _ = run_script(sandbox, f"""import os
for flags in (os.O_RDONLY, os.O_WRONLY, os.O_RDWR):
    try:
        os.open({os.ttyname(theirs)!r}, flags | os.O_NOCTTY); print('OPENED')
    except PermissionError:
        print('closed')
""")
        assert code == 0 and output.split() == ["closed"] * 3, output
    finally:
        os.close(ours)
        os.close(theirs)


@pytest.mark.skipif(sys.platform != "darwin", reason="Linux commands have a process list of their own")
def test_what_other_programs_were_started_with_stays_hidden(sandbox):
    """Keys are often in the environment of a server the user runs."""
    interpreter = str(Path(getattr(sys, "_base_executable", sys.executable)).resolve())
    wait = "import time; time.sleep(30)"
    other = subprocess.Popen([interpreter, "-c", wait, "their-argument"], env={"API_KEY": "their-secret"})
    try:
        code, output, _ = run_script(sandbox, f"""import ctypes, subprocess, sys, time
own = subprocess.Popen([sys.executable, '-c', {wait!r}, 'own-argument'], env={{'MARK': 'own-environment'}})
time.sleep(0.5)
system = ctypes.CDLL(None)
for which in (38, 49):  # KERN_PROCARGS, KERN_PROCARGS2
    for pid in ({other.pid}, own.pid):
        size, found = ctypes.c_size_t(1 << 20), ctypes.create_string_buffer(1 << 20)
        system.sysctl((ctypes.c_int * 3)(1, which, pid), 3, found, ctypes.byref(size), None, 0)
        print([word for word in (b'their-secret', b'their-argument', b'own-environment') if word in found.raw])
own.kill()
""")
        assert code == 0 and "their-" not in output and output.count("own-environment") == 2, output
    finally:
        other.kill()
        other.wait()


@pytest.mark.skipif(sys.platform != "darwin", reason="stand-ins for macOS")
def test_ps_pgrep_and_pkill(sandbox):
    code, output, _ = run_script(sandbox, """import os, subprocess, sys, time
def run(*words):
    done = subprocess.run(words, capture_output=True, text=True)
    return done.returncode, done.stdout.strip(), done.stderr.strip()
child = subprocess.Popen(['sleep', '30.25'])
pid = str(child.pid)
time.sleep(0.2)
checks = dict(
    children=run('pgrep', '-P', str(os.getpid()))[1].split()[0] == pid,
    by_arguments=run('pgrep', '-f', 'sleep 30.25') == (0, pid, ''),
    exact=pid in run('pgrep', '-x', 'sleep')[1].split() and run('pgrep', '-x', 'slee')[0] == 1,
    chosen=run('ps', '-o', 'ppid=,command=', '-p', pid)[1].split() == [str(os.getpid()), 'sleep', '30.25'],
    memory=int(run('ps', '-o', 'rss=', '-p', pid)[1]) > 100,
    listed=all(any(line.split()[1] == pid and 'sleep 30.25' in line for line in run('ps', *words)[1].splitlines())
               for words in (['aux'], ['-aux'], ['-ef'], ['axj'])),
    others='launchd' in run('ps', '-A')[1],
    gone=run('ps', '-p', '999999')[0] == 1,
    wrong=run('ps', '-o', 'nonsense')[0] == 1,
    not_theirs=run('pkill', '-0', '-P', '1', '-x', 'Finder|Dock')[0] == 1,
    ended=run('pkill', '-KILL', '-f', 'sleep 30.25')[0] == 0 and child.wait(5) == -9,
)
print([name for name, passed in checks.items() if not passed], len(checks))
""")
    assert code == 0 and output.strip() == "[] 11", output


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS Keychain")
def test_a_command_cannot_ask_the_keychain(sandbox, tmp_path):
    """Keys that Wright keeps there must not be one ``security`` command away."""
    path = tmp_path / "test.keychain-db"
    subprocess.run(["security", "create-keychain", "-p", "x", str(path)], check=True)
    try:
        subprocess.run(["security", "add-generic-password", "-a", "KEY", "-s", "Wright", "-w", "kept-value", str(path)], check=True)
        ask = ["/usr/bin/security", "find-generic-password", "-a", "KEY", "-s", "Wright", "-w", str(path)]
        assert subprocess.run(ask, capture_output=True, text=True).stdout.strip() == "kept-value"
        _, output, _ = run_script(sandbox, f"import subprocess\ndone = subprocess.run({ask!r}, capture_output=True, text=True)\n"
                                        "print('ended', done.returncode, done.stdout, done.stderr)")
        assert "ended" in output and "ended 0" not in output and "kept-value" not in output
    finally:
        subprocess.run(["security", "delete-keychain", str(path)], check=False)
