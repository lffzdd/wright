"""Shared execution values independent of the local operating system."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .execution import ExecutionPath

FileKind = Literal["file", "directory", "symlink", "other", "missing"]

__all__ = [
    "CodeAnswer",
    "CodeLookupFailed",
    "CodePlace",
    "CodeProblem",
    "CodeQuery",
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


CodeAction = Literal["definition", "references", "implementations", "describe", "outline"]


@dataclass(frozen=True)
class CodeQuery:
    """A question to a language server about ``symbol`` as it is used in ``path``; an outline needs no symbol."""

    action: CodeAction
    path: ExecutionPath
    symbol: str = ""
    line: int | None = None


@dataclass(frozen=True)
class CodePlace:
    """A place in the code. ``text`` is its line, and empty when the caller may not read the file."""

    path: ExecutionPath
    line: int
    column: int
    text: str = ""
    # Of an outline only.
    name: str = ""
    kind: str = ""
    parent: str = ""


@dataclass(frozen=True)
class CodeAnswer:
    places: tuple[CodePlace, ...] = ()
    text: str = ""
    note: str = ""


class CodeLookupFailed(RuntimeError):
    """A language server could not answer; the message says why and what to do instead."""


@dataclass(frozen=True)
class FileMetadata:
    kind: FileKind
    size: int = 0
    modified_ns: int = 0


@dataclass(frozen=True)
class DirectoryEntry:
    path: ExecutionPath
    metadata: FileMetadata
    # Where a search found it, when that is a link or below one: ``path`` is where it leads.
    link: ExecutionPath | None = None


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
    # False for a line that is only near a match; its column says nothing.
    is_match: bool = True


@dataclass(frozen=True)
class CompletedProcess:
    returncode: int
    stdout: str = ""
    stderr: str = ""
