"""Local implementation of the replaceable execution boundary."""

from __future__ import annotations

import errno
import json
import os
import queue
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import suppress
from dataclasses import replace
from functools import lru_cache
from itertools import islice
from pathlib import Path

from ...core.temp_files import private_directory
from ...domain.gateway.runtime_types import (
    DirectoryEntry,
    ExecutionPath,
    FileMetadata,
    SearchMatch,
)
from .orphan_guard import orphan_guard
from .process_group import OwnedProcessGroup


@lru_cache(maxsize=1024)
def _prefixes(value: str) -> tuple[str, ...]:
    """Every folder on the way to a path, and the path itself. Empty when it is not in plain form."""
    if os.name == "nt" or not value.startswith("/") or value.startswith("//") or os.path.normpath(value) != value:
        return ()
    ends = [index for index, char in enumerate(value) if char == "/" and index]
    return *(value[:end] for end in ends), value


@lru_cache(maxsize=64)
def _shared_prefixes(values: tuple[str, ...]) -> tuple[str, ...]:
    """The prefixes of several paths, each named once. Empty when one of the paths is not in plain form."""
    found = [_prefixes(value) for value in values]
    return tuple(dict.fromkeys(prefix for prefixes in found for prefix in prefixes)) if all(found) else ()


def _have_no_links(prefixes: tuple[str, ...]) -> bool:
    """Whether ``Path.resolve`` would give the same paths back, asked of the disk every time.

    Resolving looks at the same folders. It builds each path anew, and for
    several paths it looks at the folders they share once for each of them.
    """
    if not prefixes:
        return False
    for prefix in prefixes:
        try:
            if stat.S_ISLNK(os.lstat(prefix).st_mode):
                return False
        except OSError:
            continue  # as in a path that does not exist yet; resolving keeps the rest of it as it is
        except ValueError:
            return False
    return True


class LocalProcessHandle:
    """Adapt a local subprocess to :class:`ProcessHandle`."""

    def __init__(self, process: subprocess.Popen, backend: LocalExecutionBackend, cwd_file: Path, egress=None):
        self._process = process
        self._egress = egress
        self._backend = backend
        self._cwd_file = cwd_file
        self._cwd_result: ExecutionPath | None = None
        self._cwd_consumed = False
        self._group = OwnedProcessGroup(process.pid, reap=process.poll)
        if process.poll() is None:
            orphan_guard.add(self._group.pgid)
        self._output: queue.Queue[bytes | None] = queue.Queue(maxsize=128)
        self._pending = b""
        self._eof = False
        def collect():
            if process.stdout is not None:
                while chunk := process.stdout.read(65536):
                    self._output.put(chunk)
            self._output.put(None)
        threading.Thread(target=collect, daemon=True).start()
        if egress is not None:
            def release():
                # Background children keep the command's network until the
                # whole process group is gone.
                while self._group.alive():
                    time.sleep(0.25)
                egress.close()
            threading.Thread(target=release, name="wright-egress-release", daemon=True).start()

    def network_denials(self) -> list[dict]:
        """Hosts the egress proxy refused for this command."""
        return self._egress.denials() if self._egress is not None else []

    def read_output(self, max_bytes: int) -> bytes | None:
        if not self._pending:
            if self._eof:
                return None
            try:
                chunk = self._output.get_nowait()
            except queue.Empty:
                return b""
            if chunk is None:
                self._eof = True
                return None
            self._pending = chunk
        result, self._pending = self._pending[:max_bytes], self._pending[max_bytes:]
        return result

    def wait(self, timeout: float | None = None) -> int:
        result = self._process.wait(timeout=timeout)
        orphan_guard.remove(self._group.pgid)
        self._consume_cwd_result()
        return result

    def poll(self) -> int | None:
        value = self._process.poll()
        if value is not None:
            orphan_guard.remove(self._group.pgid)
            self._consume_cwd_result()
        return value

    @property
    def returncode(self) -> int | None:
        return self._process.returncode

    def group_alive(self) -> bool:
        return self._group.alive()

    def terminate(self, *, grace_seconds: float = 2.0) -> bool:
        stopped = self._group.terminate(grace_seconds)
        if self._egress is not None and not self.group_alive():
            self._egress.close()
        if self._process.poll() is None:
            try:
                self._process.wait(timeout=0.2)
            except subprocess.TimeoutExpired:
                pass
        return stopped and not self.group_alive()

    def cwd_result(self) -> ExecutionPath | None:
        self._consume_cwd_result()
        return self._cwd_result

    def _consume_cwd_result(self) -> None:
        if self._cwd_consumed:
            return
        self._cwd_consumed = True
        try:
            raw = self._cwd_file.read_text(encoding="utf-8").strip()
            candidate = Path(raw).resolve()
            if candidate.is_dir():
                self._cwd_result = self._backend._path_from_local(candidate)
        except (OSError, ValueError):
            self._cwd_result = None
        finally:
            # The scratch holds the command text, which can contain secrets.
            shutil.rmtree(self._cwd_file.parent, ignore_errors=True)


class LocalExecutionBackend:
    """Local filesystem/process implementation.

    This class intentionally knows nothing about permission policy or session
    access roots. ``AuthorizedExecution`` performs per-invocation checks; this
    backend only resolves and performs environment operations.
    """

    environment_id = "local"

    def __init__(
        self, workspace_dir: Path, cwd_provider: Callable[[], Path], *,
        egress_setting: Callable[[], str] = lambda: "proxy",
        network_policy: Callable[[], str] = lambda: "ask",
        local_servers: Callable[[], bool] = lambda: False,
    ):
        self.workspace_dir = Path(workspace_dir).expanduser().resolve()
        self._cwd_provider = cwd_provider
        # Read per command, so a changed sandbox.egress reaches the next one.
        self._egress_setting = egress_setting
        self._network_policy = network_policy
        self._local_servers = local_servers

    def _path_from_local(self, path: Path) -> ExecutionPath:
        value = str(path)
        if not _have_no_links(_prefixes(value)):
            value = str(path.resolve())
        return ExecutionPath(self.environment_id, value)

    def _local(self, path: ExecutionPath) -> Path:
        if path.environment_id != self.environment_id:
            raise ValueError("execution path belongs to another environment")
        return Path(self.revalidate_path(path).value)

    def cwd(self) -> ExecutionPath:
        return self._path_from_local(self._cwd_provider())

    def resolve_path(
        self, requested: str, *, cwd: ExecutionPath | None = None
    ) -> ExecutionPath:
        candidate = Path(requested).expanduser()
        if not candidate.is_absolute():
            base = Path(cwd.value) if cwd is not None else Path(self.cwd().value)
            candidate = base / candidate
        return self._path_from_local(candidate)

    def revalidate_path(self, path: ExecutionPath) -> ExecutionPath:
        if path.environment_id != self.environment_id:
            raise ValueError("execution path belongs to another environment")
        return self._path_from_local(Path(path.value))

    def paths_unchanged(self, paths: tuple[ExecutionPath, ...]) -> bool:
        """Whether ``revalidate_path`` would give every one of these back. False may only mean it must be asked."""
        return all(path.environment_id == self.environment_id for path in paths) and _have_no_links(
            _shared_prefixes(tuple(path.value for path in paths))
        )

    def display_path(self, path: ExecutionPath) -> str:
        resolved = self.revalidate_path(path)
        try:
            relative = Path(resolved.value).relative_to(self.workspace_dir)
        except ValueError:
            return resolved.value
        return relative.as_posix()

    def metadata(self, path: ExecutionPath) -> FileMetadata:
        local = self._local(path)
        try:
            stat = local.stat()
        except FileNotFoundError:
            return FileMetadata("missing")
        if local.is_file():
            kind = "file"
        elif local.is_dir():
            kind = "directory"
        elif local.is_symlink():
            kind = "symlink"
        else:
            kind = "other"
        return FileMetadata(kind, stat.st_size, stat.st_mtime_ns)

    def read_bytes(self, path: ExecutionPath, limit: int | None = None) -> bytes:
        with os.fdopen(_open_nofollow(self._local(path), os.O_RDONLY), "rb") as source:
            return source.read() if limit is None else source.read(limit)

    def read_text(
        self, path: ExecutionPath, *, encoding: str, errors: str = "strict"
    ) -> str:
        descriptor = _open_nofollow(self._local(path), os.O_RDONLY)
        with os.fdopen(descriptor, "r", encoding=encoding, errors=errors, newline="") as source:
            return source.read()

    def write_text(self, path: ExecutionPath, content: str, *, encoding: str) -> None:
        local, data = self._local(path), content.encode(encoding)
        if _replace_file(local, data):
            return
        _write_all(_open_nofollow(local, os.O_WRONLY | os.O_CREAT | os.O_TRUNC), data)

    def ensure_directory(self, path: ExecutionPath) -> None:
        self._local(path).mkdir(parents=True, exist_ok=True)

    def iter_directory(self, path: ExecutionPath) -> Iterable[DirectoryEntry]:
        root = self._local(path)
        for child in root.iterdir():
            execution_path = self._path_from_local(child)
            yield DirectoryEntry(execution_path, self.metadata(execution_path))

    def glob(self, path: ExecutionPath, pattern: str) -> Iterable[DirectoryEntry]:
        root = self._local(path)
        for child in root.glob(pattern):
            execution_path = self._path_from_local(child)
            yield DirectoryEntry(execution_path, self.metadata(execution_path))

    def iter_search_candidates(
        self,
        path: ExecutionPath,
        *,
        glob: str | None = None,
        deadline: float | None = None,
        cancellation_check: Callable[[], bool] | None = None,
    ) -> Iterable[ExecutionPath]:
        root = self._local(path)
        if root.is_file():
            # An explicit file target is already selected by the caller.  rg
            # applies --glob to directory traversal, not to a path supplied
            # explicitly on the command line.
            yield self._path_from_local(root)
            return
        if not root.is_dir():
            return

        argv = ["rg", "--files", "--null", "--color", "never"]
        if glob is not None:
            argv.extend(("--glob", glob))
        argv.extend(("--", str(root)))
        process = _start_rg(argv)
        try:
            pending = bytearray()
            stderr = bytearray()
            for stream_name, chunk in _iter_rg_chunks(
                process,
                deadline=deadline,
                cancellation_check=cancellation_check,
            ):
                if stream_name == "stderr":
                    stderr.extend(chunk)
                    continue
                pending.extend(chunk)
                while b"\0" in pending:
                    raw, _, pending = pending.partition(b"\0")
                    if not raw:
                        continue
                    candidate = Path(os.fsdecode(bytes(raw)))
                    if not candidate.is_absolute():
                        candidate = root / candidate
                    yield self._path_from_local(candidate)
            if pending:
                # Be tolerant of a compatible backend that omits the final
                # NUL, while keeping all bytes in the filename intact.
                candidate = Path(os.fsdecode(bytes(pending)))
                if not candidate.is_absolute():
                    candidate = root / candidate
                yield self._path_from_local(candidate)
            returncode = _rg_returncode(process)
            if returncode not in (0, 1):
                raise RuntimeError(
                    "ripgrep candidate enumeration failed: "
                    f"{os.fsdecode(bytes(stderr)).strip()}"
                )
        finally:
            _close_rg_process(process)

    def search_files(
        self,
        paths: Iterable[ExecutionPath],
        pattern: str,
        *,
        case_sensitive: bool = False,
        fixed_string: bool = False,
        deadline: float | None = None,
        cancellation_check: Callable[[], bool] | None = None,
    ) -> Iterable[SearchMatch]:
        """Search only the already-authorized candidate files with rg."""
        path_iterator = iter(paths)
        process: subprocess.Popen | None = None
        try:
            while True:
                _check_search_controls(deadline, cancellation_check)
                batch = list(islice(path_iterator, 128))
                if not batch:
                    break
                local_paths = [str(self._local(path)) for path in batch]
                argv = ["rg", "--json", "--color", "never", "--no-heading"]
                if not case_sensitive:
                    argv.append("--ignore-case")
                if fixed_string:
                    argv.append("--fixed-strings")
                argv.extend(("-e", pattern, "--", *local_paths))
                process = _start_rg(argv)
                try:
                    pending = bytearray()
                    stderr = bytearray()
                    for stream_name, chunk in _iter_rg_chunks(
                        process,
                        deadline=deadline,
                        cancellation_check=cancellation_check,
                    ):
                        if stream_name == "stderr":
                            stderr.extend(chunk)
                            continue
                        pending.extend(chunk)
                        while b"\n" in pending:
                            raw, _, pending = pending.partition(b"\n")
                            yield from _parse_rg_json_matches(raw, self)
                    if pending:
                        yield from _parse_rg_json_matches(pending, self)
                    returncode = _rg_returncode(process)
                    if returncode not in (0, 1):
                        raise RuntimeError(
                            f"ripgrep search failed: {os.fsdecode(bytes(stderr)).strip()}"
                        )
                finally:
                    _close_rg_process(process)
                    process = None
        finally:
            if process is not None:
                _close_rg_process(process)
            close = getattr(path_iterator, "close", None)
            if callable(close):
                close()

    def resolve_executable(self, program: str, *, cwd: ExecutionPath) -> str | None:
        """Resolve the literal program using the same clean PATH as Shell launch."""
        from .sandbox_profile import clean_environment
        self._local(cwd)
        path_sep = "\\" if sys.platform == "win32" else "/"
        if path_sep in program or (sys.platform != "win32" and "/" in program):
            candidate = (
                Path(program)
                if Path(program).is_absolute()
                else Path(cwd.value) / program
            )
        else:
            paths = clean_environment().get("PATH", os.defpath).split(os.pathsep)
            # Relative PATH entries have shell-cwd semantics, not host-agent cwd.
            search = os.pathsep.join(
                str(Path(cwd.value) / entry)
                if not Path(entry).is_absolute()
                else entry
                for entry in paths
            )
            found = shutil.which(program, path=search)
            if not found:
                return None
            candidate = Path(found)
        try:
            resolved = candidate.resolve(strict=True)
        except OSError:
            return None
        if not resolved.is_file():
            return None
        if sys.platform == "win32":
            return str(resolved)
        return str(candidate.absolute()) if os.access(resolved, os.X_OK) else None

    def start_shell(self, command: str, *, cwd: ExecutionPath, grant, egress=None) -> LocalProcessHandle:
        if grant.execution_mode not in {"sandbox", "host"}:
            raise ValueError("execution_mode must be sandbox or host")
        self._local(cwd)
        scratch = private_directory("wright-command-")
        cwd_path = scratch / "cwd"
        lease = None
        try:
            if grant.execution_mode == "host":
                from .host import launch as host_launch
                process = host_launch(command, grant, scratch, cwd_path)
            else:
                from .sandbox import launch as sandbox_launch
                from .sandbox_profile import write_git_identity
                write_git_identity(scratch, Path(cwd.value))
                local_servers = self._local_servers()
                if self._network_policy() not in {"ask", "allow"}:
                    local_servers = False
                    grant = replace(grant, network_enabled=False)
                    egress = None
                process, lease = sandbox_launch(
                    command, grant, scratch, cwd_path, egress=egress, egress_setting=self._egress_setting(),
                    local_servers=local_servers,
                )
        except Exception:
            shutil.rmtree(scratch)
            raise
        if hasattr(process, "read_output"):
            return process
        return LocalProcessHandle(process, self, cwd_path, lease)


def _open_nofollow(path: Path, flags: int) -> int:
    """Open a canonical path; a link swapped in after resolving it is refused."""
    if nofollow := getattr(os, "O_NOFOLLOW", 0):
        return os.open(path, flags | nofollow, 0o666)
    # Windows has no such flag: open without emptying the file, then check that
    # the path still names what was opened before anything is changed.
    if path.is_symlink():
        raise OSError(errno.ELOOP, "refusing to follow a link", str(path))
    descriptor = os.open(path, (flags & ~os.O_TRUNC) | getattr(os, "O_BINARY", 0), 0o666)
    try:
        if not os.path.samestat(os.fstat(descriptor), os.lstat(path)):
            raise OSError(errno.ELOOP, "refusing to follow a link", str(path))
        if flags & os.O_TRUNC:
            os.ftruncate(descriptor, 0)
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def _replace_file(path: Path, data: bytes) -> bool:
    """Swap in the new contents whole, so a full disk or a kill leaves the old ones.

    False where only writing into the file itself keeps what belongs to it (a
    hard link, another owner) or where the folder takes no new file.
    """
    try:
        # Opening it for writing checks the permission a rename would bypass.
        descriptor = _open_nofollow(path, os.O_WRONLY)
    except FileNotFoundError:
        return False
    with os.fdopen(descriptor, "wb") as existing:
        status = os.fstat(existing.fileno())
    if not stat.S_ISREG(status.st_mode) or status.st_nlink > 1:
        return False
    if hasattr(os, "geteuid") and status.st_uid != os.geteuid():
        return False
    try:
        descriptor, name = tempfile.mkstemp(prefix=".wright-write-", dir=path.parent)
    except PermissionError:
        return False
    try:
        _write_all(descriptor, data)
        if hasattr(os, "chown") and os.stat(name).st_gid != status.st_gid:
            os.chown(name, -1, status.st_gid)
        os.chmod(name, stat.S_IMODE(status.st_mode))
        os.replace(name, path)
    except PermissionError:  # a group we may not give, or a file Windows has open
        return False
    finally:
        # Never in place of the error that brought us here, such as a full disk.
        with suppress(OSError):
            os.unlink(name)
    return True


def _write_all(descriptor: int, data: bytes) -> None:
    with os.fdopen(descriptor, "wb") as target:
        target.write(data)
        target.flush()
        os.fsync(target.fileno())


def _start_rg(argv: list[str]) -> subprocess.Popen:
    """Start ``rg`` with these arguments, or Wright's slower stand-in where it is not installed."""
    try:
        return _spawn_search(argv)
    except FileNotFoundError:
        return _spawn_search([sys.executable, "-I", str(Path(__file__).with_name("rg_fallback.py")), *argv[1:]])


def _spawn_search(argv: list[str]) -> subprocess.Popen:
    return subprocess.Popen(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=False,
        bufsize=0,
        start_new_session=True,
    )


def _check_search_controls(
    deadline: float | None,
    cancellation_check: Callable[[], bool] | None,
) -> None:
    if cancellation_check is not None and cancellation_check():
        raise RuntimeError("search cancelled")
    if deadline is not None and time.monotonic() >= deadline:
        raise TimeoutError("search timed out")


def _iter_rg_chunks(
    process: subprocess.Popen,
    *,
    deadline: float | None,
    cancellation_check: Callable[[], bool] | None,
) -> Iterator[tuple[str, bytes]]:
    """Read both rg pipes without blocking on either one indefinitely."""
    chunks: queue.Queue[tuple[str, bytes | None]] = queue.Queue(maxsize=128)
    stop = threading.Event()
    def collect(name, stream):
        try:
            while not stop.is_set():
                chunk = stream.read(65536)
                while not stop.is_set():
                    try:
                        chunks.put((name, chunk or None), timeout=0.05)
                        break
                    except queue.Full:
                        continue
                if not chunk:
                    return
        except (OSError, ValueError):
            if not stop.is_set():
                chunks.put((name, None))
    pending = 0
    for name, stream in (("stdout", process.stdout), ("stderr", process.stderr)):
        if stream is not None:
            pending += 1
            threading.Thread(target=collect, args=(name, stream), daemon=True).start()
    try:
        while pending or process.poll() is None:
            _check_search_controls(deadline, cancellation_check)
            try:
                name, chunk = chunks.get(timeout=_selector_wait(deadline))
            except queue.Empty:
                continue
            if chunk is None:
                pending -= 1
            else:
                yield name, chunk
    finally:
        stop.set()


def _selector_wait(deadline: float | None) -> float:
    interval = 0.05
    if deadline is None:
        return interval
    return min(interval, max(0.0, deadline - time.monotonic()))


def _rg_returncode(process: subprocess.Popen) -> int:
    returncode = process.poll()
    if returncode is not None:
        return returncode
    try:
        return process.wait(timeout=0)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("ripgrep did not exit after closing its output") from exc


def _parse_rg_json_matches(
    raw: bytes, backend: LocalExecutionBackend
) -> Iterator[SearchMatch]:
    if not raw:
        return
    try:
        event = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return
    if event.get("type") != "match":
        return
    data = event.get("data") or {}
    path_data = data.get("path") or {}
    path_text = path_data.get("text")
    lines_data = data.get("lines") or {}
    line_text = str(lines_data.get("text", "")).rstrip("\r\n")
    if not path_text:
        return
    match_path = Path(path_text)
    if not match_path.is_absolute():
        match_path = backend.workspace_dir / match_path
    execution_path = backend._path_from_local(match_path)
    line_number = int(data.get("line_number", 0))
    for submatch in data.get("submatches") or ():
        start = int(submatch.get("start", 0))
        yield SearchMatch(
            execution_path,
            line_number,
            _utf8_column(line_text, start),
            line_text,
        )


def _close_rg_process(process: subprocess.Popen) -> None:
    if process.poll() is None:
        _terminate_process_tree(process)
    for stream in (process.stdout, process.stderr):
        if stream is not None:
            stream.close()
    if process.poll() is None:
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass


def _utf8_column(line: str, byte_offset: int) -> int:
    prefix = line.encode("utf-8")[:byte_offset]
    return len(prefix.decode("utf-8", errors="replace")) + 1


def _terminate_process_tree(process: subprocess.Popen, *, grace_seconds: float = 2.0) -> None:
    if process.poll() is not None:
        return

    def send(sig: signal.Signals) -> None:
        if os.name == "nt":
            process.terminate() if sig == signal.SIGTERM else process.kill()
            return
        try:
            group = os.getpgid(process.pid)
            if group == process.pid:
                os.killpg(group, sig)
            elif sig == signal.SIGTERM:
                process.terminate()
            else:
                process.kill()
        except ProcessLookupError:
            pass

    send(signal.SIGTERM)
    try:
        process.wait(timeout=grace_seconds)
    except subprocess.TimeoutExpired:
        send(signal.SIGTERM if os.name == "nt" else signal.SIGKILL)
        try:
            process.wait(timeout=grace_seconds)
        except subprocess.TimeoutExpired:
            return
