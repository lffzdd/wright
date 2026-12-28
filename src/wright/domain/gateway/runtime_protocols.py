"""Replaceable execution and process contracts."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Protocol, runtime_checkable

from ..policy.permission.types import InvocationGrant
from .runtime_types import (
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


@runtime_checkable
class ProcessHandle(Protocol):
    """A backend-owned process handle; no caller may depend on ``Popen``."""

    def read_output(self, max_bytes: int) -> bytes | None:
        """Return what has arrived, ``b""`` when nothing has yet, or None at the end of the output.

        Output can still arrive after the process exits, so ``b""`` is never the end.
        """
        ...

    def wait(self, timeout: float | None = None) -> int: ...

    def poll(self) -> int | None: ...

    @property
    def returncode(self) -> int | None: ...

    def group_alive(self) -> bool: ...

    def listens(self) -> bool:
        """Whether the command serves a TCP port. False where that cannot be told."""
        ...

    def listening_ports(self) -> frozenset[int]:
        """The TCP ports where this computer reaches the command. Empty where that cannot be told."""
        ...

    def terminate(self, *, grace_seconds: float = 2.0) -> bool: ...

    def cwd_result(self) -> ExecutionPath | None: ...


@runtime_checkable
class ExecutionBackend(Protocol):
    """Environment operations available to a permission-authorized wrapper."""

    environment_id: str

    def cwd(self) -> ExecutionPath: ...

    def resolve_path(
        self, requested: str, *, cwd: ExecutionPath | None = None
    ) -> ExecutionPath: ...

    def revalidate_path(self, path: ExecutionPath) -> ExecutionPath: ...

    def display_path(self, path: ExecutionPath) -> str: ...

    def metadata(self, path: ExecutionPath) -> FileMetadata: ...

    def read_bytes(self, path: ExecutionPath, limit: int | None = None) -> bytes: ...

    def read_line_range(
        self, path: ExecutionPath, *, start_line: int, end_line: int | None, limit: int, cancelled: Callable[[], bool] = ...,
    ) -> bytes: ...

    def read_text(
        self, path: ExecutionPath, *, encoding: str, errors: str = "strict"
    ) -> str: ...

    def write_text(self, path: ExecutionPath, content: str, *, encoding: str) -> None: ...

    def write_bytes(self, path: ExecutionPath, data: bytes) -> None: ...

    def ensure_directory(self, path: ExecutionPath) -> None: ...

    def glob(self, path: ExecutionPath, pattern: str) -> Iterable[DirectoryEntry]: ...

    def find_paths(
        self,
        path: ExecutionPath,
        pattern: str,
        *,
        include_hidden: bool = True,
        deadline: float | None = None,
        cancellation_check: Callable[[], bool] | None = None,
        skips: SearchSkips | None = None,
    ) -> Iterable[ExecutionPath]: ...

    def iter_search_candidates(
        self,
        path: ExecutionPath,
        *,
        glob: str | None = None,
        deadline: float | None = None,
        cancellation_check: Callable[[], bool] | None = None,
        skips: SearchSkips | None = None,
    ) -> Iterable[ExecutionPath]: ...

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
    ) -> Iterable[SearchMatch]: ...

    def search_text(
        self, text: bytes, pattern: str, *, skips: SearchSkips | None = None,
    ) -> Iterable[SearchMatch]:
        """Matches in text the caller already holds; ValueError when that is not possible, as with a wrong pattern."""
        ...

    def start_shell(self, command: str, *, cwd: ExecutionPath, grant: InvocationGrant,
                    egress: EgressDecider | None = None) -> ProcessHandle: ...

    def start_own_shell(self, command: str, *, cwd: ExecutionPath, environment: Mapping[str, str] | None = None) -> ProcessHandle:
        """Run a command the person typed, in their shell and environment. Never for the agent's commands."""
        ...


@runtime_checkable
class AuthorizedExecutionPort(Protocol):
    """One invocation's granted view of an execution backend."""

    @property
    def environment_id(self) -> str: ...

    def close(self) -> None: ...

    def cwd(self) -> ExecutionPath: ...

    def resolve_path(self, requested: str) -> ExecutionPath: ...

    def display_path(self, path: ExecutionPath) -> str: ...

    def metadata(self, path: ExecutionPath) -> FileMetadata: ...

    def read_bytes(self, path: ExecutionPath, limit: int | None = None) -> bytes: ...

    def read_line_range(
        self, path: ExecutionPath, *, start_line: int, end_line: int | None, limit: int, cancelled: Callable[[], bool] = ...,
    ) -> bytes: ...

    def read_text(self, path: ExecutionPath, *, encoding: str, errors: str = "strict") -> str: ...

    def write_text(self, path: ExecutionPath, content: str, *, encoding: str) -> None: ...

    def write_bytes(self, path: ExecutionPath, data: bytes) -> None: ...

    def check_edit(
        self, path: ExecutionPath, before: str | None, after: str, *, cancelled: Callable[[], bool] = ...,
    ) -> list[tuple[ExecutionPath, CodeProblem]]: ...

    def look_up_code(self, query: CodeQuery, *, cancelled: Callable[[], bool] = ...) -> CodeAnswer: ...

    def ensure_directory(self, path: ExecutionPath) -> None: ...

    def display_paths(self, paths: Iterable[ExecutionPath]) -> list[str | None]: ...

    def glob(
        self,
        path: ExecutionPath,
        pattern: str,
        *,
        include_hidden: bool = True,
        deadline: float | None = None,
        cancellation_check: Callable[[], bool] | None = None,
        skips: SearchSkips | None = None,
    ) -> FoundEntries: ...

    def iter_search_candidates(
        self,
        path: ExecutionPath,
        *,
        glob: str | None = None,
        deadline: float | None = None,
        cancellation_check: Callable[[], bool] | None = None,
        skips: SearchSkips | None = None,
    ) -> Iterable[ExecutionPath]: ...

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
    ) -> Iterable[SearchMatch]: ...

    def search_text(
        self, text: bytes, pattern: str, *, skips: SearchSkips | None = None,
    ) -> Iterable[SearchMatch]:
        """Matches in text the caller already holds; ValueError when that is not possible, as with a wrong pattern."""
        ...

    def start_shell(self, command: str) -> ProcessHandle: ...


@runtime_checkable
class EgressDecider(Protocol):
    """Answers, per connection, whether a sandboxed command may reach a host.

    ``decide`` may wait for the user. ``still_allowed`` never prompts; open
    tunnels call it periodically so revocation ends them.
    """

    def decide(self, host: str, port: int, *, private: bool) -> bool: ...

    def still_allowed(self, host: str, port: int, *, private: bool) -> bool: ...


@runtime_checkable
class AuthorizedNetworkPort(Protocol):
    """One invocation's granted outbound HTTP authority."""

    def request(self, method: str, url: str, *, operation: str, params=None, **kwargs): ...
