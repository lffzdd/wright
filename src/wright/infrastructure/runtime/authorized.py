"""Per-invocation capability wrapper around an execution backend."""

from __future__ import annotations

import posixpath
import time
from collections.abc import Callable, Iterable
from dataclasses import replace
from functools import lru_cache
from glob import escape as glob_escape
from itertools import islice

from ...core.alike_names import alike_names
from ...core.true_paths import FOLDS_NAMES, alike
from ...domain.gateway.runtime_protocols import ExecutionBackend, ProcessHandle
from ...domain.gateway.runtime_types import (
    CodeAnswer,
    CodeProblem,
    CodeQuery,
    DirectoryEntry,
    ExecutionPath,
    FileMetadata,
    FoundEntries,
    SearchMatch,
    SearchSkips,
)
from ...domain.policy.permission.scope import is_under
from ...domain.policy.permission.settings import MatchContext
from ...domain.policy.permission.types import (
    GrantTarget,
    InvocationGrant,
    PermissionOperation,
)

# How old the last look at the policy may be while a search goes through its
# files, the same as for running commands. Asking for each of several thousand
# files took most of the time of a search.
_SEARCH_RECHECK_SECONDS = 0.1
# How soon a running command ends after what allowed it is withdrawn. Each check reads the permission files.
_REVALIDATE_SECONDS = 0.5
# Paths looked up on the disk together, so that a folder they share is asked about once.
_SEARCH_GROUP = 128
# Looking for a file of the same name elsewhere in the project, for a path that is not there.
_SUGGEST_SECONDS = 0.5
_SUGGESTED = 3


class AuthorizedExecution:
    """Enforce an immutable :class:`InvocationGrant` on every backend call."""

    def __init__(
        self,
        backend: ExecutionBackend,
        grant: InvocationGrant,
        *,
        validator: Callable[[], None] | None = None,
        process_validator: Callable[[], None] | None = None,
        egress=None,
    ):
        if backend.environment_id != grant.environment_id:
            raise ValueError("grant and execution backend use different environments")
        self._backend = backend
        self.grant = grant
        self._closed = False
        self._blocked_alike = tuple(f"{alike(path.value)}/" for path in grant.blocked_paths)
        self._validator = validator
        self._process_validator = process_validator
        # Decides per host for a sandboxed command's egress proxy; absent, the
        # command stays offline.
        self._egress = egress

    @property
    def environment_id(self) -> str:
        return self.grant.environment_id

    def close(self) -> None:
        self._closed = True

    def end_interaction(self) -> None:
        """The tool call has returned: later egress questions are answered without the user."""
        end = getattr(self._egress, "end_interaction", None)
        if callable(end):
            end()

    def _ensure_open(self) -> None:
        if self._closed:
            raise PermissionError("authorized execution is closed")
        if self._validator is not None:
            self._validator()

    def _operation(self, operation: PermissionOperation) -> None:
        self._ensure_open()
        if operation not in self.grant.operations:
            raise PermissionError(f"invocation is not authorized for {operation}")

    def _target(self, path: ExecutionPath, operation: PermissionOperation) -> ExecutionPath:
        self._operation(operation)
        self._ensure_blocked_roots_unchanged()
        return self._granted(path, operation)

    def _granted(self, path: ExecutionPath, operation: PermissionOperation) -> ExecutionPath:
        """The part of :meth:`_target` that depends on the path."""
        if path.environment_id != self.environment_id:
            raise PermissionError("path belongs to another execution environment")
        current = self._backend.revalidate_path(path)
        self._ensure_allowed(current, operation)
        return current

    def _ensure_allowed(self, current: ExecutionPath, operation: PermissionOperation) -> None:
        """Whether the grant covers a path that was just looked up."""
        self._ensure_not_under_blocked(current)
        self._ensure_not_denied(current, operation)
        if operation == "file_write":
            self._ensure_writable(current)
        if not any(
            item.operation == operation and _matches(current, item)
            for item in self.grant.targets
        ):
            raise PermissionError("path is outside this invocation grant")
        if self.grant.open_read and not any(_is_under(current, root) for root in self.grant.shell_readable) \
                and not self._backend.commands_read(current):
            raise PermissionError("this place is closed to commands and needs its own approval")

    def _look_at(self, paths: list[ExecutionPath]) -> list[DirectoryEntry]:
        """Where each path leads now and what is there."""
        look_at = getattr(self._backend, "look_at", None)
        if callable(look_at):
            return look_at(paths)
        current = [self._backend.revalidate_path(path) for path in paths]
        return [DirectoryEntry(path, self._backend.metadata(path)) for path in current]

    def _search_targets(self, paths: Iterable[ExecutionPath]) -> Iterable[DirectoryEntry]:
        """The paths a search may read. Every path is checked, the policy at least every 0.1 s.

        A match goes through :meth:`_target`, and the paths of a glob through
        :meth:`_ensure_unchanged`, before the caller sees them.
        """
        checked: float | None = None
        remaining = iter(paths)
        out_of_time: TimeoutError | None = None
        while out_of_time is None:
            group: list[ExecutionPath] = []
            try:
                for path in islice(remaining, _SEARCH_GROUP):
                    group.append(path)
            except TimeoutError as exc:
                out_of_time = exc  # what was found before it still counts
            if not group:
                break
            group = [path for path in group if path.environment_id == self.environment_id]
            for path, entry in zip(group, self._look_at(group), strict=True):
                try:
                    if self._closed or checked is None or time.monotonic() - checked >= _SEARCH_RECHECK_SECONDS:
                        checked = None
                        self._ensure_unchanged()
                        checked = time.monotonic()
                    self._ensure_allowed(entry.path, "file_read")
                    if entry.path != path:
                        self._ensure_allowed(path, "file_read")
                        entry = replace(entry, link=path)
                except PermissionError:
                    continue
                yield entry
        if out_of_time is not None:
            raise out_of_time

    def _ensure_unchanged(self) -> None:
        """The part of :meth:`_target` for reading that is the same for every path."""
        self._operation("file_read")
        self._ensure_blocked_roots_unchanged()

    def cwd(self) -> ExecutionPath:
        self._ensure_open()
        if self.grant.cwd.environment_id != self.environment_id:
            raise PermissionError("cwd belongs to another execution environment")
        current = self._backend.revalidate_path(self.grant.cwd)
        if current != self.grant.cwd:
            raise PermissionError("Working directory changed since approval")
        return current

    def resolve_path(self, requested: str) -> ExecutionPath:
        self._ensure_open()
        path = self._backend.resolve_path(requested, cwd=self.cwd())
        for operation in ("file_read", "file_write"):
            try:
                return self._target(path, operation)
            except PermissionError:
                continue
        raise PermissionError("path is outside this invocation grant")

    def display_path(self, path: ExecutionPath) -> str:
        self._ensure_open()
        current = self._backend.revalidate_path(path)
        self._ensure_not_blocked(current)
        return self._backend.display_path(current)

    def metadata(self, path: ExecutionPath) -> FileMetadata:
        return self._backend.metadata(self._target(path, "file_read"))

    def suggest_paths(self, path: ExecutionPath) -> tuple[str, list[str]]:
        """For a path that is not there: the nearest folder above it, if its own is missing too, and what may be meant.

        Only names inside the folders that commands may read anyway, and none that is hidden or denied.
        """
        self._operation("file_read")
        self._ensure_blocked_roots_unchanged()
        root = next((root for root in self.grant.shell_readable if _is_under(path, root) and path != root), None)
        if root is None:
            return "", []
        folder, name = path.parent, path.name
        while folder != root and self._backend.metadata(folder).kind != "directory":
            folder, name = folder.parent, folder.name
        there = {found.name: found for found in self._backend.find_paths(folder, "*", include_hidden=True)}
        meant = [there[near] for near in alike_names(there, name)]
        try:
            meant += islice(self._backend.iter_search_candidates(
                root, glob=f"**/{glob_escape(path.name)}", deadline=time.monotonic() + _SUGGEST_SECONDS), _SUGGESTED)
        except TimeoutError:
            pass
        shown: list[str] = []
        for found in dict.fromkeys(meant):
            try:
                self._ensure_not_under_blocked(found)
                self._ensure_not_denied(found, "file_read")
            except PermissionError:
                continue
            shown.append(self._backend.display_path(found))
        return (self._backend.display_path(folder) if folder != path.parent else ""), shown[:_SUGGESTED]

    def read_bytes(self, path: ExecutionPath, limit: int | None = None) -> bytes:
        return self._backend.read_bytes(self._target(path, "file_read"), limit)

    def read_line_range(
        self, path: ExecutionPath, *, start_line: int, end_line: int | None, limit: int, cancelled: Callable[[], bool] = lambda: False,
    ) -> bytes:
        return self._backend.read_line_range(
            self._target(path, "file_read"), start_line=start_line, end_line=end_line, limit=limit, cancelled=cancelled,
        )

    def read_text(self, path: ExecutionPath, *, encoding: str, errors: str = "strict") -> str:
        return self._backend.read_text(
            self._target(path, "file_read"), encoding=encoding, errors=errors
        )

    def write_text(self, path: ExecutionPath, content: str, *, encoding: str) -> None:
        self._backend.write_text(self._target(path, "file_write"), content, encoding=encoding)

    def write_bytes(self, path: ExecutionPath, data: bytes) -> None:
        self._backend.write_bytes(self._target(path, "file_write"), data)

    def check_edit(
        self, path: ExecutionPath, before: str | None, after: str, *, cancelled: Callable[[], bool] = lambda: False,
    ) -> list[tuple[ExecutionPath, CodeProblem]]:
        """Errors that an edit caused, also in other files; see the backend."""
        check = getattr(self._backend, "check_edit", None)
        if check is None:
            return []
        current = self._target(path, "file_write")
        return check(current, before, after, hidden=self.grant.blocked_paths, cancelled=cancelled)

    def look_up_code(self, query: CodeQuery, *, cancelled: Callable[[], bool] = lambda: False) -> CodeAnswer:
        """What a language server knows about a symbol.

        A place in a file this call may not read, such as an installed package,
        is given without its line of code; one that is denied is left out.
        """
        current = self._target(query.path, "file_read")
        answer = self._backend.look_up_code(
            replace(query, path=current), hidden=self.grant.blocked_paths, cancelled=cancelled)
        paths = list(dict.fromkeys(place.path for place in answer.places))
        readable: dict[ExecutionPath, bool] = {}
        for path, entry in zip(paths, self._look_at(paths), strict=True):
            try:
                self._ensure_not_under_blocked(entry.path)
                self._ensure_not_denied(entry.path, "file_read")
            except PermissionError:
                continue
            try:
                self._ensure_allowed(entry.path, "file_read")
                readable[path] = True
            except PermissionError:
                readable[path] = False
        self._ensure_unchanged()
        return replace(answer, places=tuple(
            place if readable[place.path] else replace(place, text="")
            for place in answer.places if place.path in readable
        ))

    def ensure_directory(self, path: ExecutionPath) -> None:
        """Create only a parent explicitly covered by a file-write grant."""

        self._operation("file_write")
        current = self._backend.revalidate_path(path)
        self._ensure_not_blocked(current)
        self._ensure_writable(current)
        if not any(
            item.operation == "file_write"
            and (
                (item.recursive and _is_under(current, item.path))
                or current == item.path.parent
            )
            for item in self.grant.targets
        ):
            raise PermissionError("directory is outside this invocation grant")
        self._backend.ensure_directory(current)

    def display_paths(self, paths: Iterable[ExecutionPath]) -> list[str | None]:
        """Names for the results of a search, as its last step. None for a path that may not be shown (any more).

        Every path is checked again, and after that the policy, once for all of
        them: what changed while the search ran is seen here at the latest.
        """
        paths = list(paths)
        named = [(path, self._backend.display_path(path)) for path in dict.fromkeys(paths)]
        names: dict[ExecutionPath, str] = {}
        for (path, name), entry in zip(named, self._look_at([path for path, _ in named]), strict=True):
            try:
                self._ensure_allowed(entry.path, "file_read")
            except PermissionError:
                continue
            if entry.path == path:  # not a link by now, whose target the name would give away
                names[path] = name
        self._ensure_unchanged()
        return [names.get(path) for path in paths]

    def glob(
        self,
        path: ExecutionPath,
        pattern: str,
        *,
        include_hidden: bool = True,
        deadline: float | None = None,
        cancellation_check: Callable[[], bool] | None = None,
        skips: SearchSkips | None = None,
    ) -> FoundEntries:
        """Everything a pattern finds that may be read, given out only as a whole.

        Asking for the policy takes far longer than finding a path. So it is not
        asked for each one, but after the last one: a change at any time during
        the search, or a protected folder that moved, leaves no result at all.
        """
        current = self._target(path, "file_read")
        found: list[DirectoryEntry] = []
        complete = True
        try:
            for entry in self._search_targets(self._backend.find_paths(
                current, pattern, include_hidden=include_hidden, deadline=deadline,
                cancellation_check=cancellation_check, skips=skips,
            )):
                found.append(entry)
        except TimeoutError:
            complete = False
        self._ensure_unchanged()
        return FoundEntries(tuple(found), complete)

    def iter_search_candidates(
        self,
        path: ExecutionPath,
        *,
        glob: str | None = None,
        deadline: float | None = None,
        cancellation_check: Callable[[], bool] | None = None,
        skips: SearchSkips | None = None,
    ) -> Iterable[ExecutionPath]:
        current = self._target(path, "file_read")
        metadata = self._backend.metadata(current)
        if metadata.kind not in {"file", "directory"}:
            return
        candidates = self._backend.iter_search_candidates(
            current,
            glob=glob,
            deadline=deadline,
            cancellation_check=cancellation_check,
            skips=skips,
        )
        try:
            for entry in self._search_targets(candidates):
                if entry.metadata.kind == "file":
                    yield entry.path
        finally:
            close = getattr(candidates, "close", None)
            if callable(close):
                close()

    def search_text(
        self, text: bytes, pattern: str, *, skips: SearchSkips | None = None,
    ) -> Iterable[SearchMatch]:
        return self._backend.search_text(text, pattern, skips=skips)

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
        """Pass only revalidated candidates to the backend content search."""
        candidates = (entry.path for entry in self._search_targets(paths) if entry.metadata.kind == "file")
        matches = self._backend.search_files(
            candidates,
            pattern,
            case_sensitive=case_sensitive,
            fixed_string=fixed_string,
            context=context,
            deadline=deadline,
            cancellation_check=cancellation_check,
            skips=skips,
        )
        try:
            for match in matches:
                try:
                    authorized = self._target(match.path, "file_read")
                except PermissionError:
                    continue
                yield replace(match, path=authorized)
        finally:
            close = getattr(matches, "close", None)
            if callable(close):
                close()
            close = getattr(candidates, "close", None)
            if callable(close):
                close()

    def start_shell(self, command: str, *, reachable_ports: tuple[int, ...] = ()) -> ProcessHandle:
        """Run the approved command text in a local process.

        The platform backend must enforce the immutable sandbox profile.
        """
        self._operation("shell")
        if self.grant.command is not None and (
            self.grant.subject != command or self.grant.command != command
        ):
            raise PermissionError("shell command differs from the approved command")
        for path in (*self.grant.shell_readable, *self.grant.shell_writable, *self.grant.shell_readonly, *self.grant.blocked_paths):
            if self._backend.revalidate_path(path) != path:
                raise PermissionError("Sandbox resource changed since approval")
        cwd = self.cwd()
        grant = replace(self._with_denied_resources(self.grant), reachable_ports=reachable_ports)
        if grant.command_argv:
            import shlex

            from ...domain.policy.permission.settings import direct_command_argv
            literal = direct_command_argv(command)
            resolve = getattr(self._backend, "resolve_executable", None)
            if not literal or not callable(resolve) or resolve(literal[0], cwd=cwd) != grant.command_argv[0] or literal[1:] != grant.command_argv[1:] or self._backend.resolve_path(grant.command_argv[0], cwd=cwd).value != grant.executable_target:
                raise PermissionError("Command program changed since approval")
            # Pin the actual launch entry to the canonical program. Its contents
            # remain under the same host-binary trust boundary as other tools.
            command = shlex.join(grant.command_argv)
        options = {"egress": self._egress} if self._egress is not None else {}
        handle = self._backend.start_shell(command, cwd=cwd, grant=grant, **options)
        if self._process_validator is not None:
            import threading

            def monitor():
                while handle.group_alive():
                    try:
                        self._process_validator()
                    except Exception:
                        handle.terminate(grace_seconds=0)
                        return
                    time.sleep(_REVALIDATE_SECONDS)

            threading.Thread(target=monitor, daemon=True).start()
        return handle

    def _ensure_not_denied(self, path: ExecutionPath, operation: PermissionOperation) -> None:
        context = MatchContext(session_origin=self.grant.origin, files=((path.value, operation),))
        if any(rule.matches(rule.tool_name, path.value, effect="deny", context=context) for rule in self.grant.denied_rules):
            raise PermissionError("path is denied by a permission rule")

    def _with_denied_resources(self, grant: InvocationGrant) -> InvocationGrant:
        """Name deny rules as sandbox paths. A sandbox cannot evaluate rule patterns."""
        blocked, readonly = list(grant.blocked_paths), list(grant.shell_readonly)
        for rule in grant.denied_rules:
            if rule.tool_name != "*":
                continue
            root = ExecutionPath(self.environment_id, rule.resource_root(grant.origin))
            paths = [root] if rule.kind == "directory" else [
                entry.path for entry in self._backend.glob(root, rule.pattern)
            ]
            target = blocked if not rule.operations or "file_read" in rule.operations else readonly
            target.extend(path for path in paths if path not in target)
        return replace(grant, blocked_paths=tuple(blocked), shell_readonly=tuple(readonly))

    def _ensure_writable(self, path: ExecutionPath) -> None:
        for root in self.grant.shell_readonly:
            if self._backend.revalidate_path(root) != root:
                raise PermissionError("Read-only boundary changed since approval")
            if _is_under(path, root):
                raise PermissionError("path is read-only")

    def _ensure_not_blocked(self, path: ExecutionPath) -> None:
        self._ensure_blocked_roots_unchanged()
        self._ensure_not_under_blocked(path)

    def _ensure_blocked_roots_unchanged(self) -> None:
        # The same look at the disk for all of them together, where the backend can.
        unchanged = getattr(self._backend, "paths_unchanged", None)
        if callable(unchanged) and unchanged(self.grant.blocked_paths):
            return
        for root in self.grant.blocked_paths:
            if self._backend.revalidate_path(root) != root:
                raise PermissionError("Protected boundary changed since approval")

    def _ensure_not_under_blocked(self, path: ExecutionPath) -> None:
        if any(_is_under(path, blocked) for blocked in self.grant.blocked_paths) or self._is_blocked_alike(path):
            raise PermissionError("path is protected from this invocation")

    def _is_blocked_alike(self, path: ExecutionPath) -> bool:
        """For a protected file that does not exist yet: it has no stored spelling that all others lead to."""
        return FOLDS_NAMES and f"{alike(path.value)}/".startswith(self._blocked_alike)


@lru_cache(maxsize=1024)
def _is_plain(value: str) -> bool:
    """An absolute POSIX path without repeated slashes, ``.`` or ``..``, as a resolved path is."""
    return value.startswith("/") and not value.startswith("//") and posixpath.normpath(value) == value


def _is_under(path: ExecutionPath, root: ExecutionPath) -> bool:
    if path.environment_id != root.environment_id:
        return False
    if _is_plain(path.value) and _is_plain(root.value):
        # What is_under answers for such paths, without splitting both of them:
        # a search asks this of every file and every protected folder.
        return path.value == root.value or path.value.startswith(root.value.rstrip("/") + "/")
    try:
        return is_under(path.value, root.value)
    except ValueError:
        return False


def _matches(path: ExecutionPath, target: GrantTarget) -> bool:
    return (_is_under(path, target.path) and _is_under(target.path, path)) or (target.recursive and _is_under(path, target.path))
