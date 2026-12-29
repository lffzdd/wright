"""Local implementation of the replaceable execution boundary."""

from __future__ import annotations

import base64
import binascii
import errno
import json
import os
import queue
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import suppress
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

from ...core.temp_files import private_directory
from ...core.true_paths import is_true_name, resolved, stored, true_path
from ...domain.gateway.runtime_types import (
    CodeAnswer,
    CodeLookupFailed,
    CodeProblem,
    CodeQuery,
    DirectoryEntry,
    ExecutionPath,
    FileMetadata,
    SearchMatch,
    SearchSkips,
)
from ...domain.policy.permission.environment import withheld_variables
from .host import person_environment
from .listeners import listening_ports, listens
from .orphan_guard import orphan_guard
from .path_glob import find_paths
from .process_group import OwnedProcessGroup
from .sandbox_log import sandbox_log
from .sandbox_profile import commands_read

# Files searched by one rg. The first group is small, so that a common pattern
# is answered at once; later ones save starting it hundreds of times.
_FIRST_BATCH, _BATCH = 128, 512
_TEXT_SEARCH_SECONDS = 10
# Windows takes 32,767 characters for a whole command line.
_BATCH_CHARS = 24_000 if os.name == "nt" else 200_000
# One line of rg's output. It holds the whole matching line and every match in it,
# which for a minified file can be hundreds of megabytes.
_MAX_EVENT_BYTES = 32_000_000
_LINE_PIECE = 1_000_000
# As much as Git looks at to tell a binary file.
_BINARY_HEAD = 8_000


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


def _are_true(prefixes: tuple[str, ...]) -> bool:
    """Whether resolving would give the same paths back, asked of the disk every time.

    That is, none is a link or spelled in another way than it is stored.

    Resolving looks at the same folders. It builds each path anew, and for
    several paths it looks at the folders they share once for each of them.
    """
    if not prefixes:
        return False
    for prefix in prefixes:
        try:
            link, name = stored(prefix)
            if link or not is_true_name(prefix, name):
                return False
        except OSError:
            continue  # as in a path that does not exist yet; resolving keeps the rest of it as it is
        except ValueError:
            return False
    return True


def _leads_straight(folder: str, known: dict[str, bool]) -> bool:
    """Whether an absolute path is in plain form, spelled as stored, and has no link in it. ``known`` keeps the folders above for a group."""
    if folder not in known:
        above, slash, name = folder.rpartition("/")
        known[folder] = bool(slash) and name not in {"", ".", ".."} and _leads_straight(above, known) and _are_true((folder,))
    return known[folder]


def _metadata_of(status: os.stat_result) -> FileMetadata:
    kind = "file" if stat.S_ISREG(status.st_mode) else "directory" if stat.S_ISDIR(status.st_mode) else "other"
    return FileMetadata(kind, status.st_size, status.st_mtime_ns)


class LocalProcessHandle:
    """Adapt a local subprocess to :class:`ProcessHandle`."""

    def __init__(self, process: subprocess.Popen, backend: LocalExecutionBackend, cwd_file: Path, egress=None,
                 *, confined: bool = False):
        self._process = process
        self._egress = egress
        self._confined = confined
        self._backend = backend
        self._cwd_file = cwd_file
        self._cwd_result: ExecutionPath | None = None
        self._cwd_consumed = False
        self._cwd_reading = threading.Lock()
        # On Linux the sandbox stays for what the shell leaves running, and tells its exit code here.
        self._shell_ended: int | None = getattr(process, "shell_ended", None)
        self._shell_code: int | None = None
        self._ending = threading.Lock()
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

    def withheld_variables(self) -> tuple[str, ...]:
        """Names of the user's variables that a sandboxed command does not get, since they look like secrets."""
        return withheld_variables(person_environment()) if self._confined else ()

    def sandbox_refusals(self) -> list[dict[str, str]]:
        """What the sandbox kept this command from, where the system tells: ``program``, ``operation`` and ``target``."""
        mark = getattr(self._process, "sandbox_mark", "")
        return sandbox_log.refusals(mark) if mark else []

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

    def _exit_code(self) -> int | None:
        value = self._process.poll()
        with self._ending:
            if self._shell_ended is not None:
                try:
                    told = os.read(self._shell_ended, 16)
                except BlockingIOError:
                    return value
                os.close(self._shell_ended)
                self._shell_ended = None
                if told:
                    self._shell_code = int(told)
                    try:  # with nothing left running the sandbox ends right behind the shell
                        self._process.wait(timeout=0.05)
                    except subprocess.TimeoutExpired:
                        pass
            return self._process.poll() if self._shell_code is None else self._shell_code

    def wait(self, timeout: float | None = None) -> int:
        deadline = None if timeout is None else time.monotonic() + timeout
        while (result := self._exit_code()) is None:
            if self._shell_ended is None:
                result = self._process.wait(timeout=None if deadline is None else max(0, deadline - time.monotonic()))
                break
            if deadline is not None and time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(self._process.args, timeout or 0)
            time.sleep(0.01)
        orphan_guard.remove(self._group.pgid)
        self._consume_cwd_result()
        return result

    def poll(self) -> int | None:
        value = self._exit_code()
        if value is not None:
            orphan_guard.remove(self._group.pgid)
            self._consume_cwd_result()
        return value

    @property
    def returncode(self) -> int | None:
        return self._process.returncode if self._shell_code is None else self._shell_code

    def group_alive(self) -> bool:
        return self._group.alive()

    def listens(self) -> bool:
        return not self._group.leader_reused() and listens(self._group.pgid)

    def listening_ports(self) -> frozenset[int]:
        return frozenset() if self._group.leader_reused() else listening_ports(self._group.pgid)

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
        # Several threads see the command end. The later ones wait here, or they would take no folder for the answer.
        with self._cwd_reading:
            if self._cwd_consumed:
                return
            self._cwd_consumed = True
            self._read_cwd_file()

    def _read_cwd_file(self) -> None:
        try:
            raw = self._cwd_file.read_text(encoding="utf-8").strip()
            candidate = Path(raw).resolve()
            if candidate.is_dir():
                self._cwd_result = self._backend._path_from_local(candidate)
        except (OSError, ValueError):
            self._cwd_result = None
        finally:
            # The scratch holds the command text, which can contain secrets.
            if self._process.poll() is None:
                # What the shell left running reaches the network through a socket in there.
                threading.Thread(target=self._remove_scratch_at_end, name="wright-scratch-removal", daemon=True).start()
            else:
                shutil.rmtree(self._cwd_file.parent, ignore_errors=True)

    def _remove_scratch_at_end(self) -> None:
        while self._process.poll() is None:
            time.sleep(0.25)
        shutil.rmtree(self._cwd_file.parent, ignore_errors=True)


# Look-around and back-references, which rg's own engine refuses. Other patterns stay with it:
# it says so when one can never match, such as one with a line break, and PCRE2 does not.
_NEEDS_PCRE2 = re.compile(r"\(\?<?[=!]|\\[1-9]")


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
        cache_limit_gb: Callable[[], int] = lambda: 0,
        edit_checker: Callable[..., list[tuple[Path, CodeProblem]]] | None = None,
        code_lookup: Callable[..., CodeAnswer] | None = None,
    ):
        self.workspace_dir = resolved(workspace_dir)
        self._cwd_provider = cwd_provider
        # Read per command, so a changed sandbox.egress reaches the next one.
        self._egress_setting = egress_setting
        self._network_policy = network_policy
        self._local_servers = local_servers
        self._cache_limit_gb = cache_limit_gb
        self._edit_checker = edit_checker
        self._code_lookup = code_lookup

    def _path_from_local(self, path: Path) -> ExecutionPath:
        value = str(path)
        if not _are_true(_prefixes(value)):
            value = str(true_path(path.resolve()))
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
            candidate = (self.workspace_dir if self._names_from_workspace(requested, base) else base) / candidate
        return self._path_from_local(candidate)

    def _names_from_workspace(self, requested: str, base: Path) -> bool:
        """Whether a relative path is spelled as results show it, from the project folder.

        Results name files from there, also while the session is in a folder below.
        Taken from that folder, ``web/src/a.ts`` would mean ``web/web/src/a.ts``. Only
        a path that starts like the folder itself is meant: any other may be a new
        file here, whatever the project has under that name.
        """
        first = Path(requested).parts[:1]
        if not first or requested.startswith(".") or not base.is_relative_to(self.workspace_dir):
            return False
        return base.relative_to(self.workspace_dir).parts[:1] == first and not os.path.lexists(base / first[0])

    def revalidate_path(self, path: ExecutionPath) -> ExecutionPath:
        if path.environment_id != self.environment_id:
            raise ValueError("execution path belongs to another environment")
        return self._path_from_local(Path(path.value))

    def paths_unchanged(self, paths: tuple[ExecutionPath, ...]) -> bool:
        """Whether ``revalidate_path`` would give every one of these back. False may only mean it must be asked."""
        return all(path.environment_id == self.environment_id for path in paths) and _are_true(
            _shared_prefixes(tuple(path.value for path in paths))
        )

    def look_at(self, paths: list[ExecutionPath]) -> list[DirectoryEntry]:
        """``revalidate_path`` and ``metadata`` for a group, asking the disk once about a folder they share."""
        known: dict[str, bool] = {"": True}
        return [self._look_at(path, known) for path in paths]

    def _look_at(self, path: ExecutionPath, known: dict[str, bool]) -> DirectoryEntry:
        folder, _, name = path.value.rpartition("/")
        if os.name != "nt" and path.environment_id == self.environment_id and name not in {"", ".", ".."} \
                and _leads_straight(folder, known):
            try:
                status = os.lstat(path.value)
                if not stat.S_ISLNK(status.st_mode) and _are_true((path.value,)):
                    return DirectoryEntry(path, _metadata_of(status))
            except FileNotFoundError:
                return DirectoryEntry(path, FileMetadata("missing"))
            except (OSError, ValueError):
                pass
        current = self.revalidate_path(path)
        try:
            return DirectoryEntry(current, self.metadata(current))
        except OSError:
            return DirectoryEntry(current, FileMetadata("other"))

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

    def read_line_range(
        self, path: ExecutionPath, *, start_line: int, end_line: int | None, limit: int,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> bytes:
        """Some lines of a file too large to load, at most ``limit`` bytes of them."""
        with os.fdopen(_open_nofollow(self._local(path), os.O_RDONLY), "rb") as source:
            skip = start_line - 1
            piece = source.read(_LINE_PIECE)
            while piece and skip:
                if cancelled():
                    return b""
                ends = piece.count(b"\n")
                if ends < skip:
                    skip -= ends
                    piece = source.read(_LINE_PIECE)
                    continue
                at = -1
                for _ in range(skip):
                    at = piece.index(b"\n", at + 1)
                piece, skip = piece[at + 1:] or source.read(_LINE_PIECE), 0
            wanted = bytearray()
            left = None if end_line is None else end_line - start_line + 1
            while piece and len(wanted) < limit and not cancelled():
                if left is not None and (ends := piece.count(b"\n")) >= left:
                    at = -1
                    for _ in range(left):
                        at = piece.index(b"\n", at + 1)
                    wanted += piece[:at + 1]
                    break
                left = None if left is None else left - ends
                wanted += piece
                piece = source.read(_LINE_PIECE)
            return bytes(wanted[:limit])

    def read_text(
        self, path: ExecutionPath, *, encoding: str, errors: str = "strict"
    ) -> str:
        descriptor = _open_nofollow(self._local(path), os.O_RDONLY)
        with os.fdopen(descriptor, "r", encoding=encoding, errors=errors, newline="") as source:
            return source.read()

    def write_text(self, path: ExecutionPath, content: str, *, encoding: str) -> None:
        self.write_bytes(path, content.encode(encoding))

    def write_bytes(self, path: ExecutionPath, data: bytes) -> None:
        local = self._local(path)
        if _replace_file(local, data):
            return
        _write_all(_open_nofollow(local, os.O_WRONLY | os.O_CREAT | os.O_TRUNC), data)

    def ensure_directory(self, path: ExecutionPath) -> None:
        self._local(path).mkdir(parents=True, exist_ok=True)

    def glob(self, path: ExecutionPath, pattern: str) -> Iterable[DirectoryEntry]:
        """What a deny rule covers, for the sandbox: without a time limit and with hidden files."""
        root = self._local(path)
        for child in root.glob(pattern):
            execution_path = self._path_from_local(child)
            yield DirectoryEntry(execution_path, self.metadata(execution_path))

    def find_paths(
        self,
        path: ExecutionPath,
        pattern: str,
        *,
        include_hidden: bool = True,
        deadline: float | None = None,
        cancellation_check: Callable[[], bool] | None = None,
        skips: SearchSkips | None = None,
    ) -> Iterable[ExecutionPath]:
        """Paths as they are spelled in the tree: a link is not followed to its target here."""
        def unreadable():
            if skips is not None:
                skips.unreadable += 1

        for found in find_paths(
            str(self._local(path)), pattern, include_hidden=include_hidden, unreadable=unreadable,
            check=lambda: _check_search_controls(deadline, cancellation_check),
        ):
            yield ExecutionPath(self.environment_id, found)

    def iter_search_candidates(
        self,
        path: ExecutionPath,
        *,
        glob: str | None = None,
        deadline: float | None = None,
        cancellation_check: Callable[[], bool] | None = None,
        skips: SearchSkips | None = None,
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
        listed = False
        try:
            stderr = bytearray()
            for raw in _iter_rg_records(
                process, b"\0", stderr, deadline=deadline, cancellation_check=cancellation_check,
            ):
                listed = True
                # rg puts the folder it was given, which is resolved, before each name.
                yield ExecutionPath(self.environment_id, os.path.join(root, os.fsdecode(raw)))
            returncode = _rg_returncode(process)
            _count_unreadable(stderr, skips)
            # A folder that cannot be read also ends in an error code; the rest of the list is good.
            if returncode not in (0, 1) and not (listed or _only_unreadable(stderr)):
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
        context: int = 0,
        deadline: float | None = None,
        cancellation_check: Callable[[], bool] | None = None,
        skips: SearchSkips | None = None,
    ) -> Iterable[SearchMatch]:
        """Search only the already-authorized candidate files with rg."""
        path_iterator = iter(paths)
        skips = skips if skips is not None else SearchSkips()
        size = _FIRST_BATCH
        try:
            while True:
                _check_search_controls(deadline, cancellation_check)
                batch = _next_batch(path_iterator, size)
                if not batch:
                    break
                size = _BATCH
                # Looked at once more just before rg opens them. One that became a
                # link since it was authorized is left out, as is one that is gone.
                local_paths = [
                    path.value for path, entry in zip(batch, self.look_at(batch), strict=True)
                    if entry.path == path and entry.metadata.kind == "file"
                ]
                if not local_paths:
                    continue
                argv = ["rg", "--json", "--color", "never", "--no-heading"]
                if not fixed_string and _NEEDS_PCRE2.search(pattern):
                    argv.extend(("--engine", "auto"))
                if not case_sensitive:
                    argv.append("--ignore-case")
                if fixed_string:
                    argv.append("--fixed-strings")
                if context:
                    argv.extend(("--context", str(context)))
                argv.extend(("-e", pattern, "--", *local_paths))
                yield from self._search_batch(argv, skips, deadline, cancellation_check)
        finally:
            close = getattr(path_iterator, "close", None)
            if callable(close):
                close()

    def search_text(
        self, text: bytes, pattern: str, *, skips: SearchSkips | None = None,
    ) -> Iterator[SearchMatch]:
        folder = private_directory("wright-search-")
        try:
            path = folder.resolve() / "text"
            path.write_bytes(text.replace(b"\0", b" "))  # or it would count as binary
            yield from self.search_files(
                [self._path_from_local(path)], pattern,
                deadline=time.monotonic() + _TEXT_SEARCH_SECONDS, skips=skips,
            )
        except TimeoutError as exc:
            raise ValueError(f"The search took longer than {_TEXT_SEARCH_SECONDS} s; use a simpler pattern") from exc
        except RuntimeError as exc:
            raise ValueError(str(exc)) from exc
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def _search_batch(
        self, argv: list[str], skips: SearchSkips, deadline: float | None, cancellation_check: Callable[[], bool] | None,
    ) -> Iterator[SearchMatch]:
        process = _start_rg(argv)
        try:
            stderr = bytearray()
            finished = False
            binary: dict[str, bool] = {}
            for raw in _iter_rg_records(
                process, b"\n", stderr, limit=_MAX_EVENT_BYTES, deadline=deadline, cancellation_check=cancellation_check,
            ):
                event = _rg_event(raw)
                if event is None:
                    skips.oversized += len(raw) >= _MAX_EVENT_BYTES
                    continue
                finished = finished or event.get("type") == "summary"
                if event.get("type") not in {"match", "context"}:
                    continue
                name = _rg_bytes((event.get("data") or {}).get("path"))
                path = Path(os.fsdecode(name))
                if not name:
                    continue
                if not path.is_absolute():
                    path = self.workspace_dir / path
                value = str(path)
                if value not in binary:
                    # rg searches a binary file that is named to it, unlike one it finds itself.
                    binary[value] = _is_binary(path)
                    skips.binary += binary[value]
                if not binary[value]:
                    yield from _rg_lines(event, self._path_from_local(path))
            returncode = _rg_returncode(process)
            # rg sums up after it has searched, also when some of the files could
            # not be read. It does not get there with a pattern it rejects.
            if returncode not in (0, 1) and not finished:
                problem = _pattern_problem(os.fsdecode(bytes(stderr)).strip())
                hint = (
                    "\nTo find this text as it is, set fixed_string=true; in a regex, put \\ before ( [ { and the like."
                    if "regex parse error" in problem else ""
                )
                if "is not allowed in a regex" in problem:
                    problem, hint = problem.split("\n")[0], (
                        "\nA pattern matches within one line. Search for one of the lines; context shows those around it."
                    )
                raise RuntimeError(f"ripgrep search failed: {problem}{hint}")
            _count_unreadable(stderr, skips)
        finally:
            _close_rg_process(process)

    def commands_read(self, path: ExecutionPath) -> bool:
        """Whether a sandboxed command can read this path although nobody authorized it."""
        return commands_read(self._local(path))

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

    def check_edit(
        self, path: ExecutionPath, before: str | None, after: str, *,
        hidden: tuple[ExecutionPath, ...] = (), cancelled: Callable[[], bool] = lambda: False,
    ) -> list[tuple[ExecutionPath, CodeProblem]]:
        """Errors that a written edit caused, when a language server for the file is installed."""
        if self._edit_checker is None:
            return []
        found = self._edit_checker(
            Path(path.value), before, after, workspace=self.workspace_dir, cancelled=cancelled,
            hidden=[Path(place.value) for place in hidden],
        )
        return [(ExecutionPath(self.environment_id, str(place)), problem) for place, problem in found]

    def look_up_code(
        self, query: CodeQuery, *, hidden: tuple[ExecutionPath, ...] = (), cancelled: Callable[[], bool] = lambda: False,
    ) -> CodeAnswer:
        """What the language server of the file knows about a symbol. Raises CodeLookupFailed."""
        if self._code_lookup is None:
            raise CodeLookupFailed("No language server is available here. Use grep instead")
        self._local(query.path)
        return self._code_lookup(
            query, workspace=self.workspace_dir, files=self.files_ending_in, cancelled=cancelled,
            hidden=[Path(place.value) for place in hidden],
        )

    def files_ending_in(self, folder: Path, endings: Iterable[str]) -> Iterator[Path]:
        """What a search of ``folder`` would look at, without what Git ignores."""
        glob = f"*.{{{','.join(sorted(ending.lstrip('.') for ending in endings))}}}"
        for path in self.iter_search_candidates(self._path_from_local(folder), glob=glob):
            yield Path(path.value)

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
                from .command_cache import add_installed, add_packages, project_cache
                from .sandbox import launch as sandbox_launch
                from .sandbox_profile import make_home
                cache = project_cache(Path(grant.project or grant.origin or cwd.value), limit_gb=self._cache_limit_gb())
                if cache is not None:
                    rust = "cargo" in command or any(Path(folder, "Cargo.toml").is_file() for folder in (cwd.value, grant.origin or cwd.value))
                    add_installed(cache, rust=rust)
                    add_packages(cache, command, (Path(cwd.value), Path(grant.origin or cwd.value)))
                home = make_home(scratch, cache, grant, Path(cwd.value))
                local_servers = self._local_servers()
                if self._network_policy() not in {"ask", "allow"}:
                    grant = replace(grant, network_enabled=False)
                    egress = None
                process, lease = sandbox_launch(
                    command, grant, scratch, cwd_path, egress=egress, egress_setting=self._egress_setting(),
                    local_servers=local_servers, cache=cache, home=home,
                )
        except Exception:
            shutil.rmtree(scratch)
            raise
        if hasattr(process, "read_output"):
            return process
        return LocalProcessHandle(process, self, cwd_path, lease, confined=grant.execution_mode == "sandbox")

    def start_own_shell(
        self, command: str, *, cwd: ExecutionPath, environment: Mapping[str, str] | None = None,
    ) -> LocalProcessHandle:
        from .host import launch_own

        self._local(cwd)
        scratch = private_directory("wright-command-")
        cwd_path = scratch / "cwd"
        try:
            process = launch_own(command, Path(cwd.value), scratch, cwd_path, environment)
        except Exception:
            shutil.rmtree(scratch)
            raise
        return process if hasattr(process, "read_output") else LocalProcessHandle(process, self, cwd_path)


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
    """Read both rg pipes without blocking on either one indefinitely.

    Each pipe is closed by the thread that reads it. Closed from here, its number could
    already belong to the next search when a read that was about to start begins.
    """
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
        finally:
            stream.close()
    pending = 0
    for name, stream in (("stdout", process.stdout), ("stderr", process.stderr)):
        if stream is not None:
            pending += 1
            threading.Thread(target=collect, args=(name, stream), daemon=True).start()
    try:
        while pending or process.poll() is None:
            _check_search_controls(deadline, cancellation_check)
            if not pending:
                # Nothing more to read: it is about to end.
                with suppress(subprocess.TimeoutExpired):
                    process.wait(timeout=_selector_wait(deadline))
                continue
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


def _iter_rg_records(
    process: subprocess.Popen,
    separator: bytes,
    stderr: bytearray,
    *,
    limit: int | None = None,
    deadline: float | None,
    cancellation_check: Callable[[], bool] | None,
) -> Iterator[bytes]:
    """The parts of rg's output between separators. Of one longer than ``limit``, only its beginning is kept."""
    parts: list[bytes] = []
    size = 0
    for stream_name, chunk in _iter_rg_chunks(process, deadline=deadline, cancellation_check=cancellation_check):
        if stream_name == "stderr":
            stderr.extend(chunk)
            continue
        for number, piece in enumerate(chunk.split(separator)):
            if number:  # a separator came before this one
                if parts:
                    yield b"".join(parts)
                parts, size = [], 0
            if limit is not None:
                piece = piece[:limit - size]
            if piece:
                parts.append(piece)
                size += len(piece)
    if parts:
        # Be tolerant of a compatible backend that omits the final separator.
        yield b"".join(parts)


def _next_batch(paths: Iterator[ExecutionPath], size: int) -> list[ExecutionPath]:
    batch: list[ExecutionPath] = []
    characters = 0
    for path in paths:
        batch.append(path)
        characters += len(path.value) + 3
        # One more path, of any length the system allows, must still fit.
        if len(batch) >= size or characters >= _BATCH_CHARS:
            break
    return batch


def _unreadable_lines(stderr: bytes) -> list[bytes]:
    """rg names each file or folder it could not read; these end with the system's error number."""
    return [line for line in bytes(stderr).splitlines() if b"(os error " in line]


def _only_unreadable(stderr: bytes) -> bool:
    return bool(stderr) and len(_unreadable_lines(stderr)) == len(bytes(stderr).strip().splitlines())


def _count_unreadable(stderr: bytes, skips: SearchSkips | None) -> None:
    if skips is not None:
        # 2 and 3: gone since it was listed, which is as if it had never been there.
        skips.unreadable += sum(
            not line.rstrip().endswith((b"(os error 2)", b"(os error 3)")) for line in _unreadable_lines(stderr)
        )


def _is_binary(path: Path) -> bool:
    try:
        with os.fdopen(_open_nofollow(path, os.O_RDONLY), "rb") as source:
            head = source.read(_BINARY_HEAD)
    except OSError:
        return False
    return b"\0" in head and not head.startswith((b"\xff\xfe", b"\xfe\xff"))  # UTF-16, which rg decodes


def _selector_wait(deadline: float | None) -> float:
    interval = 0.05
    if deadline is None:
        return interval
    return min(interval, max(0.0, deadline - time.monotonic()))


def _pattern_problem(message: str) -> str:
    """What rg's own engine says of a pattern that both engines refuse: that names the place."""
    first = re.search(r"default regex engine error:\s*~+\n(.*?)\n~+", message, re.DOTALL)
    return first[1] if first else message


def _rg_returncode(process: subprocess.Popen) -> int:
    returncode = process.poll()
    if returncode is not None:
        return returncode
    try:
        return process.wait(timeout=0)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("ripgrep did not exit after closing its output") from exc


def _rg_event(raw: bytes) -> dict | None:
    """One line of rg's JSON. Of one that was cut short, what arrived, if that includes the matching line."""
    try:
        return json.loads(raw)
    except ValueError:
        pass
    # Quotes inside a string are escaped, so neither of these can be text of the file.
    head, matches, rest = raw.partition(b'"submatches":[')
    whole, more, _ = rest.rpartition(b'},{"match":')
    if not more:
        return None
    try:
        return json.loads(head + matches + whole + b"}]}}")
    except ValueError:
        return None


def _rg_bytes(value: dict | None) -> bytes:
    """rg gives text as such, and in base64 where it is not UTF-8."""
    value = value or {}
    if "text" in value:
        return str(value["text"]).encode("utf-8", errors="surrogateescape")
    try:
        return base64.b64decode(value.get("bytes", ""))
    except (binascii.Error, TypeError, ValueError):
        return b""


def _rg_lines(event: dict, path: ExecutionPath) -> Iterator[SearchMatch]:
    """Every match of a matching line, or the one line near a match."""
    data = event["data"]
    line = _rg_bytes(data.get("lines")).rstrip(b"\r\n")
    text = line.decode("utf-8", errors="replace")
    if event["type"] == "context":
        yield SearchMatch(path, int(data.get("line_number", 0)), 1, text, is_match=False)
        return
    counted = column = 0
    for submatch in data.get("submatches") or ():
        start = int(submatch.get("start", 0))
        # Only what lies between two matches is counted: a line can be long and have many.
        column += len(line[counted:start].decode("utf-8", errors="replace"))
        counted = start
        yield SearchMatch(path, int(data.get("line_number", 0)), column + 1, text)


def _close_rg_process(process: subprocess.Popen) -> None:
    """End the search. That ends the threads that read its pipes, and they close them."""
    if process.poll() is None:
        _terminate_process_tree(process)
    if process.poll() is None:
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass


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
