"""Shared execution values independent of the local operating system."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .execution import ExecutionPath

FileKind = Literal["file", "directory", "symlink", "other", "missing"]

__all__ = [
    "CodeProblem",
    "CompletedProcess",
    "DirectoryEntry",
    "EditorUnavailable",
    "ExecutionPath",
    "FileKind",
    "FileMetadata",
    "FoundEntries",
    "SearchMatch",
    "SearchSkips",
]


class EditorUnavailable(OSError):
    """The person's text editor does not start. Carries the command that was tried."""


@dataclass(frozen=True)
class CodeProblem:
    """An error a language server found. Lines and columns count from 1."""

    line: int
    column: int
    message: str
    code: str = ""


@dataclass(frozen=True)
class FileMetadata:
    kind: FileKind
    size: int = 0
    modified_ns: int = 0


@dataclass(frozen=True)
class DirectoryEntry:
    path: ExecutionPath
    metadata: FileMetadata


@dataclass(frozen=True)
class FoundEntries:
    """What a glob found. Not ``complete`` when its time ran out first."""

    entries: tuple[DirectoryEntry, ...]
    complete: bool = True


@dataclass
class SearchSkips:
    """What a search had to leave out, counted while it runs."""

    unreadable: int = 0
    binary: int = 0
    oversized: int = 0


@dataclass(frozen=True)
class SearchMatch:
    path: ExecutionPath
    line: int
    column: int
    text: str


@dataclass(frozen=True)
class CompletedProcess:
    returncode: int
    stdout: str = ""
    stderr: str = ""
