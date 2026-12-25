"""Microsoft MXC for Windows Shell commands, plus cleanup for legacy accounts."""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import wright.infrastructure.runtime.windows_native as native

from ...core.file_lock import FileLock
from ...core.paths import wright_home
from ...domain.gateway.runtime_types import ExecutionPath
from .process_group import process_start
from .sandbox_profile import (
    SandboxUnavailable,
    clean_environment,
    git_control_paths,
    profile_paths,
    trust_repositories,
)
from .shell_script import powershell_launch_script

_LOCK = threading.RLock()
_SOURCE = Path(__file__).with_name("mxc")


def runtime_dir() -> Path:
    return wright_home() / "sandbox" / "windows"


def _read() -> dict:
    path = runtime_dir() / "state.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"state": "setup_required"}


def _write_state(state):
    path = runtime_dir() / "state.json"
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as file:
        json.dump(state, file)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temporary, path)


def _setup_running(state):
    pid = state.get("bootstrap_pid")
    if pid:
        return native.process_identity(pid) == state.get("bootstrap_started")
    return time.time() - state.get("started_at", 0) < 300


def _find_tool(name):
    # Do not let the Windows executable search implicitly select a project-local broker.
    paths = [Path(item) for item in os.get_exec_path() if item and Path(item).is_absolute()]
    return next((p / name for p in paths if (p / name).is_file()), None)


def _native_x64() -> bool:
    # CI can run x64 Python under emulation on an ARM64 host.
    process = ctypes.c_ushort()
    machine = ctypes.c_ushort()
    query = native.bind(native.kernel, "IsWow64Process2", [
        native.w.HANDLE, ctypes.POINTER(ctypes.c_ushort), ctypes.POINTER(ctypes.c_ushort),
    ])
    native.check(query(-1, ctypes.byref(process), ctypes.byref(machine)))
    return machine.value == 0x8664  # IMAGE_FILE_MACHINE_AMD64


def _tools():
    node = _find_tool("node.exe")
    shell = _find_tool("pwsh.exe")
    if not shell:
        if not _native_x64():
            raise SandboxUnavailable("Microsoft MXC requires PowerShell 7 on Windows ARM64")
        shell = _find_tool("powershell.exe")
    if not node or not shell:
        raise SandboxUnavailable("Microsoft MXC requires Node.js and PowerShell")
    return node.resolve(), shell.resolve()


def _installation():
    return runtime_dir() / "mxc"


def status() -> dict:
    result = {"platform": "win32", "provider": "Microsoft MXC", "available": False,
              "state": "setup_required", "detail": "Run wright --sandbox-setup for Microsoft MXC", "requires_admin": False}
    try:
        if _read().get("accounts"):
            return dict(result, detail="Run wright --sandbox-cleanup for legacy sandbox accounts first", requires_admin=True)
        root = _installation()
        if (root / "ready.json").is_file():
            node, shell = _tools()
            if json.loads((root / "ready.json").read_text(encoding="utf-8")) != [str(node), str(shell)]:
                raise SandboxUnavailable("Windows runtime changed. Run wright --sandbox-setup again")
            for name in ("runner.mjs", "policy.mjs", "package-lock.json"):
                if (root / name).read_bytes() != (_SOURCE / name).read_bytes():
                    raise SandboxUnavailable("MXC runtime changed. Run wright --sandbox-setup again")
            if not (root / "node_modules/@microsoft/mxc-sdk/package.json").is_file():
                raise SandboxUnavailable("Missing Microsoft MXC SDK")
            return dict(result, available=True, state="ready", detail="")
    except (OSError, ValueError, SandboxUnavailable) as error:
        return dict(result, state="failed", detail=str(error))
    return result


def initialize(*, cleanup: bool = False, elevated: bool = False) -> dict:
    root = runtime_dir()
    root.mkdir(parents=True, exist_ok=True)
    with _LOCK, FileLock(root / "setup.lock"):
        if _read().get("accounts"):
            if cleanup:
                return _cleanup_legacy(elevated)
            raise SandboxUnavailable(status()["detail"])
        install = _installation()
        if cleanup:
            if install.exists():
                shutil.rmtree(install)
            return status()
        node, shell = _tools()
        install.mkdir(exist_ok=True)
        ready = install / "ready.json"
        ready.unlink(missing_ok=True)
        for name in ("package.json", "package-lock.json", "runner.mjs", "policy.mjs"):
            shutil.copyfile(_SOURCE / name, install / name)
        npm = _find_tool("npm.cmd")
        if not npm:
            raise SandboxUnavailable("Microsoft MXC setup requires npm")
        subprocess.run([npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=install,
                       check=True, timeout=180, creationflags=subprocess.CREATE_NO_WINDOW, stdout=subprocess.DEVNULL)
        with TemporaryDirectory() as tmp:
            scratch = Path(tmp).resolve()
            probe = "Write-Output WRIGHT_MXC_OK"
            if shell.name.lower() == "pwsh.exe":
                probe = "if ($PSVersionTable.PSVersion.Major -lt 7) { throw 'PowerShell 7 required' }\n" + probe
            request = _request(node, shell, probe, scratch, scratch, scratch / "cwd", [], [], [], False)
            process = _start(node, request, scratch)
            try:
                code = process.wait(timeout=25)
                output = (scratch / "output.log").read_text(encoding="utf-8", errors="replace")
                if code or output.strip() != "WRIGHT_MXC_OK":
                    raise SandboxUnavailable(f"Microsoft MXC PowerShell probe failed ({code}): {output[:500]}")
            finally:
                process.stdin.close()
        ready.write_text(json.dumps([str(node), str(shell)]), encoding="utf-8")
        return status()


def _cleanup_legacy(elevated):
    root = runtime_dir()
    native.private_directory(str(root), native.current_sid())
    state = _read()
    if state.get("state") == "initializing" and _setup_running(state):
        raise SandboxUnavailable("Windows sandbox cleanup is already in progress")
    recover_leases()
    if _leases():
        raise SandboxUnavailable("Stop active legacy Shell commands before cleanup")
    state.pop("bootstrap_pid", None)
    state.pop("bootstrap_started", None)
    for name in ("windows_setup.py", "windows_native.py", "windows_wfp.py"):
        shutil.copyfile(Path(__file__).with_name(name), root / name)
    state["state"] = "initializing"
    state["started_at"] = time.time()
    _write_state(state)
    interpreter = str(Path(getattr(sys, "_base_executable", sys.executable)).resolve())
    argv = [interpreter, "-E", "-s", "-S", str(root / "windows_setup.py"), str(root), "cleanup"]
    # Standalone runners import only the two neighboring trusted modules.
    try:
        if elevated:
            result = subprocess.run(argv, check=False, creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode:
                raise SandboxUnavailable(_read().get("error", "Windows sandbox setup failed"))
        else:
            shell = ctypes.WinDLL("shell32", use_last_error=True)
            execute = native.bind(shell, "ShellExecuteW", [native.w.HWND, native.w.LPCWSTR, native.w.LPCWSTR,
                                 native.w.LPCWSTR, native.w.LPCWSTR, ctypes.c_int], ctypes.c_ssize_t)
            result = execute(None, "runas", interpreter, subprocess.list2cmdline(argv[1:]), str(root), 0)
            if result <= 32:
                raise SandboxUnavailable("Administrator initialization was not completed; retry setup")
    except Exception as error:
        # The child may have journaled accounts and ACLs before failing.
        state = _read()
        state.update(state="failed", error=str(error))
        _write_state(state)
        raise
    return status()


def _lease_file() -> Path:
    return runtime_dir() / "leases.json"


def _leases() -> dict:
    path = _lease_file()
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _write_leases(data):
    path = _lease_file()
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as file:
        json.dump(data, file)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temporary, path)


def _cleanup_lease(data, key):
    lease = data[key]
    for path in lease["paths"]:
        if not Path(path).exists():
            continue
        native.acl(path, lease["capability"], 0, remove=True)
        if path in lease["worker_paths"] and not any(other_key != key and path in other["worker_paths"] and other["worker"] == lease["worker"]
                   for other_key, other in data.items()):
            native.acl(path, lease["worker"], 0, remove=True)
    del data[key]


def recover_leases() -> None:
    """Job close kills children after a crash; remove only our journaled ACEs."""
    with _LOCK, FileLock(runtime_dir() / "leases.lock"):
        data = _leases()
        for key, lease in list(data.items()):
            # PID plus creation time prevents PID reuse from retaining stale ACLs.
            if list(process_start(lease["pid"]) or ()) != lease["started"]:
                _cleanup_lease(data, key)
        _write_leases(data)


def _request(node, shell, command, cwd, scratch, cwd_file, readable, writable, denied, online, temporary=""):
    env = clean_environment()
    env.update(HOME=str(scratch), USERPROFILE=str(scratch), LOCALAPPDATA=str(scratch), APPDATA=str(scratch),
               TEMP=temporary or str(scratch), TMP=temporary or str(scratch), GIT_CONFIG_NOSYSTEM="1", PSModulePath=str(shell.parent / "Modules"))
    trust_repositories(env)
    script = powershell_launch_script(command, scratch, cwd_file)
    wrapper = scratch / "launch.ps1"
    wrapper.write_text("[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)\n" + script, encoding="utf-8-sig")
    args = [str(shell), "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(wrapper)]
    tools = [node.parent, shell.parent, Path(sys.base_prefix), Path(sys._base_executable).resolve().parent]
    git = _find_tool("git.exe")
    if git:
        tools.append(Path(git).resolve().parent)
    tools = [path for path in tools if path != Path.home() and path != Path(path.anchor)]
    write = set(writable) | {scratch}
    read = (set(readable) | set(tools)) - write
    return {"command": subprocess.list2cmdline(args), "workingDirectory": str(cwd), "environment": env,
            "filesystem": {"readonlyPaths": sorted(map(str, read)), "readwritePaths": sorted(map(str, write)),
                           "deniedPaths": sorted(map(str, denied))}, "online": online}


def _broker_environment() -> dict[str, str]:
    """The SDK runs Windows tools by name; one from Git or the user must not take their place."""
    env = clean_environment()
    system = str(Path(os.environ["SystemRoot"]) / "System32")
    env["PATH"] = os.pathsep.join(item for item in (system, env.get("PATH", "")) if item)
    return env


def _start(node, request, scratch):
    root = _installation()
    with (scratch / "output.log").open("wb") as output:
        process = subprocess.Popen([str(node), str(root / "runner.mjs")], cwd=root, env=_broker_environment(),
                                   stdin=subprocess.PIPE, stdout=output, stderr=subprocess.STDOUT,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        process.stdin.write((json.dumps(request) + "\n").encode())
        process.stdin.flush()
    except OSError:
        process.stdin.close()
        process.wait(timeout=5)
        raise
    return process


def launch(command, grant, scratch: Path, cwd_file: Path):
    with _LOCK:
        readiness = status()
        if not readiness["available"]:
            raise SandboxUnavailable(readiness["detail"])
        node, shell = _tools()
        readable, writable = profile_paths(grant)
        protected = [Path(p.value) for p in grant.shell_readonly]
        protected.extend(p for p in git_control_paths(grant) if p.exists())
        denied = [Path(p.value) for p in grant.blocked_paths if Path(p.value).exists()]
        request = _request(node, shell, command, Path(grant.cwd.value).resolve(), scratch.resolve(), cwd_file.resolve(),
                           readable + protected, [p for p in writable if p not in protected], denied, grant.network_enabled, grant.temporary)
        return WindowsProcessHandle(_start(node, request, scratch), scratch, cwd_file)


class WindowsProcessHandle:
    def __init__(self, process, scratch, cwd_file):
        self.process, self.scratch, self.cwd_file = process, scratch, cwd_file
        self.offset = 0
        self._cwd = None

        self._lock = threading.Lock()
        self._released = False

    def read_output(self, max_bytes):
        with self._lock:
            if self._released:
                return None
            return self._read(max_bytes)

    def _read(self, max_bytes):
        done = self.poll() is not None
        with (self.scratch / "output.log").open("rb") as output:
            output.seek(self.offset)
            chunk = output.read(max_bytes)
        self.offset += len(chunk)
        if done and not chunk:
            self._release()
            return None
        return chunk

    def poll(self):
        return self.process.poll()

    @property
    def returncode(self):
        return self.process.returncode

    def wait(self, timeout=None):
        return self.process.wait(timeout=timeout)

    def group_alive(self):
        return self.poll() is None

    def terminate(self, *, grace_seconds=2.0):
        self.process.stdin.close()
        try:
            self.wait(timeout=max(grace_seconds, 5))
        except subprocess.TimeoutExpired:
            return False
        with self._lock:
            self._release()
        return True

    def _release(self):
        if self._released:
            return
        self._released = True
        self.process.stdin.close()
        self.cwd_result()
        shutil.rmtree(self.scratch, ignore_errors=True)

    def cwd_result(self):
        if self._cwd is None and self.poll() is not None:
            try:
                raw = self.cwd_file.read_text(encoding="utf-8")
                if Path(raw).is_absolute():
                    self._cwd = ExecutionPath("local", str(Path(raw).resolve()))
            except (OSError, ValueError):
                pass
        return self._cwd
