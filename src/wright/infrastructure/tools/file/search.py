"""Directory listing, globbing, and content grep search tools."""

from __future__ import annotations

import time
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import Any

from ....domain.gateway.runtime_types import (
    DirectoryEntry,
    ExecutionPath,
    SearchMatch,
    SearchSkips,
)
from ....domain.model.tool import ToolResult
from ....domain.model.tool_definition import ALL_ROLES, Tool
from ....domain.model.tool_runtime import ToolRuntime
from ....utils.line_excerpt import around
from .common import (
    _backend,
    _describe_file_read,
    _not_a,
    _safe_path,
    result_room,
)
from .listing_text import files_with_counts, lines_by_file, with_paths_as_text

# Characters of one matching line, and of all matches in one result.
MAX_GREP_LINE_CHARS = 500
MAX_GREP_CHARS = 20_000
# Lines that may be shown on either side of a match.
MAX_CONTEXT = 20
# What a search may take. After that it returns what it has found.
SEARCH_SECONDS = 20
# A result that is full still names the files with more matches: how long that may take, and its characters.
REST_SECONDS = 2
MAX_REST_CHARS = 2_000


def _count(number: int, one: str, many: str) -> str:
    return f"{number:,} {one if number == 1 else many}"


def _outcome(*notes: str, truncated: bool, incomplete: bool, skips: SearchSkips) -> dict[str, Any]:
    """The fields that tell the model what its result leaves out, and nothing when it is whole."""
    said = [note for note in notes if note]
    if skips.unreadable:
        said.append(f"{_count(skips.unreadable, 'file or folder', 'files or folders')} could not be read.")
    if skips.binary:
        said.append(f"{_count(skips.binary, 'binary file also matches', 'binary files also match')}; not shown.")
    if skips.oversized:
        said.append(f"{_count(skips.oversized, 'matching line is', 'matching lines are')} too long to show.")
    fields: dict[str, Any] = {"truncated": truncated or incomplete}
    if incomplete:
        fields["incomplete"] = True
    if said:
        fields["note"] = " ".join(said)
    return fields


def list_directory(
    directory: str = ".",
    include_hidden: bool = False,
    max_entries: int = 200,
    runtime: ToolRuntime | None = None,
) -> ToolResult:
    try:
        assert runtime is not None
        runtime.raise_if_cancelled()
        backend = _backend(runtime)
        safe_directory = _safe_path(directory, runtime)
        directory_meta = backend.metadata(safe_directory)
        if directory_meta.kind != "directory":
            return _not_a("directory", safe_directory, directory_meta, runtime, data={"entries": []})
        max_entries = max(1, min(int(max_entries), 2_000))
        skips = SearchSkips()
        listing = backend.glob(
            safe_directory, "*", include_hidden=include_hidden,
            deadline=time.monotonic() + SEARCH_SECONDS, cancellation_check=runtime.is_cancelled, skips=skips,
        )
        found = sorted(
            (entry for entry in listing.entries if include_hidden or not _found_at(entry).name.startswith(".")),
            key=lambda item: _found_at(item).name.lower(),
        )
        shown = found[:max_entries]
        names = backend.display_paths([entry.path for entry in shown])
        shown_directory = backend.display_path(safe_directory)
        entries = [
            {
                "name": _found_at(entry).name,
                **_named(entry, name, safe_directory, shown_directory),
                "type": entry.metadata.kind,
                "size": entry.metadata.size if entry.metadata.kind == "file" else None,
            }
            for entry, name in zip(shown, names, strict=True) if name is not None
        ]
        truncated = len(found) > len(shown)
        data = {
            "directory": shown_directory,
            "entries": entries,
            **_outcome(
                f"Not finished after {SEARCH_SECONDS} s: the folder has more entries." if not listing.complete else "",
                f"The folder has {len(found):,} entries; only the first {len(shown):,} are listed. Use glob to find particular names." if truncated else "",
                truncated=truncated, incomplete=not listing.complete, skips=skips,
            ),
        }
        return ToolResult.success(data, model_data=with_paths_as_text(data, "entries"))
    except Exception as e:
        return ToolResult.fail(str(e), data={"entries": []})


def _found_at(entry: DirectoryEntry) -> ExecutionPath:
    return entry.link or entry.path


def _nothing_below(root: ExecutionPath, shown_root: str) -> str:
    """For an empty result: the folder, when it is not the project's own, may not be the one that was meant."""
    return "" if shown_root == "." else f"Nothing matches below {root.value}, where this search started."


def _named(entry: DirectoryEntry, name: str, root: ExecutionPath, shown_root: str) -> dict[str, str]:
    """The path to show for an entry below ``root``. A link keeps its own name and says where it leads."""
    if entry.link is None:
        return {"path": name}
    below = Path(entry.link.value).relative_to(root.value).as_posix()
    return {"path": below if shown_root == "." else f"{shown_root.rstrip('/')}/{below}", "leads_to": name}


def glob_files(
    pattern: str,
    directory: str = ".",
    include_hidden: bool = False,
    max_results: int = 200,
    runtime: ToolRuntime | None = None,
) -> ToolResult:
    """Find workspace paths by name/path pattern without invoking a shell."""
    try:
        assert runtime is not None
        runtime.raise_if_cancelled()
        if not pattern or Path(pattern).is_absolute() or ".." in Path(pattern).parts:
            return ToolResult.fail("pattern must be a non-empty glob relative to directory, without ..")
        backend = _backend(runtime)
        root = _safe_path(directory, runtime)
        if (now := backend.metadata(root)).kind != "directory":
            return _not_a("directory", root, now, runtime, data={"matches": []})
        max_results = max(1, min(int(max_results), 2_000))
        skips = SearchSkips()
        search = backend.glob(
            root, pattern, include_hidden=include_hidden,
            deadline=time.monotonic() + SEARCH_SECONDS, cancellation_check=runtime.is_cancelled, skips=skips,
        )
        root_parts = tuple(part for part in root.value.rstrip("/").split("/") if part)
        # A link can lead to a hidden path, or to one that was found as well.
        # A path of its own comes last, so that it wins over a link to it.
        found = {
            entry.path: entry for entry in sorted(search.entries, key=lambda entry: entry.link is None)
            if include_hidden or not any(
                part.startswith(".") for part in [part for part in entry.path.value.split("/") if part][len(root_parts):]
            )
        }
        shown = sorted(found, key=lambda path: path.value)[:max_results]
        shown_root = backend.display_path(root)
        matches = [
            {**_named(found[path], name, root, shown_root), "type": found[path].metadata.kind}
            for path, name in zip(shown, backend.display_paths(shown), strict=True) if name is not None
        ]
        truncated = len(found) > len(shown)
        data = {
            "matches": matches,
            **_outcome(
                f"The search was not finished: it was stopped after {SEARCH_SECONDS} s. Not every folder was looked into, so paths "
                "may be missing. Narrow it with directory, or with a pattern that starts with a folder." if not search.complete else "",
                f"{len(found):,} paths match{'' if search.complete else ' so far'}; only the first {len(shown):,} are listed. Narrow pattern or directory to see others." if truncated else "",
                "" if matches or not search.complete else _nothing_below(root, shown_root),
                truncated=truncated, incomplete=not search.complete, skips=skips,
            ),
        }
        return ToolResult.success(data, model_data=with_paths_as_text(data, "matches"))
    except Exception as e:
        return ToolResult.fail(str(e), data={"matches": []})


def _within(places: list[tuple[str, int]], room: int) -> str:
    """The files and their number of lines. What does not fit is summed up by folder, and at last cut."""
    files = "\n".join(f"{name}: {count}" for name, count in places)
    if len(files) <= room:
        return files
    folders: dict[str, list[int]] = {}
    for name, count in places:
        folders.setdefault(str(PurePosixPath(name).parent), []).append(count)
    lines: list[str] = []
    for folder, counts in folders.items():
        line = f"{folder}/: {sum(counts)} in {_count(len(counts), 'file', 'files')}"
        room -= len(line) + 1
        if room < 0:
            lines.append(f"and {_count(len(folders) - len(lines), 'more folder', 'more folders')}")
            break
        lines.append(line)
    return "\n".join(lines)


def grep_files(
    pattern: str,
    path: str = ".",
    glob: str | None = None,
    case_sensitive: bool = False,
    fixed_string: bool = False,
    max_results: int = 100,
    context: int = 0,
    files_only: bool = False,
    runtime: ToolRuntime | None = None,
) -> ToolResult:
    """Search file contents with ripgrep and return structured locations."""
    try:
        assert runtime is not None
        runtime.raise_if_cancelled()
        if not pattern:
            return ToolResult.fail("pattern cannot be empty", data={"matches": []})
        target = _safe_path(path, runtime)
        if (now := _backend(runtime).metadata(target)).kind == "missing":
            return _not_a("file or directory", target, now, runtime, data={"matches": []})
        max_results = max(1, min(int(max_results), 2_000))
        context = 0 if files_only else max(0, min(int(context), MAX_CONTEXT))
        room = result_room(runtime, MAX_GREP_CHARS)
        rest_room = min(MAX_REST_CHARS, room // 8)
        room -= rest_room
        found: list[SearchMatch] = []
        in_files: dict[ExecutionPath, set[int]] = {}
        hits = 0
        limit = ""
        rest: dict[ExecutionPath, set[int]] = {}  # lines with matches that are not shown, once the result is full
        rest_until = 0.0
        incomplete = False
        total_chars = 0
        shown_from = 0  # the column the last excerpt was cut around
        skips = SearchSkips()
        backend = _backend(runtime)
        deadline = time.monotonic() + SEARCH_SECONDS

        def cancelled() -> bool:
            if limit and time.monotonic() >= rest_until:
                raise TimeoutError
            return runtime.is_cancelled()

        candidates = backend.iter_search_candidates(
            target,
            glob=glob,
            deadline=deadline,
            cancellation_check=cancelled,
            skips=skips,
        )
        search = backend.search_files(
            candidates,
            pattern,
            case_sensitive=case_sensitive,
            fixed_string=fixed_string,
            context=context,
            deadline=deadline,
            cancellation_check=cancelled,
            skips=skips,
        )
        rest_known = True
        try:
            for match in search:
                runtime.raise_if_cancelled()
                if files_only:
                    in_files.setdefault(match.path, set()).add(match.line)
                    if time.monotonic() >= deadline:
                        raise TimeoutError
                    continue
                if limit:
                    if match.is_match and not (found and (match.path, match.line) == (found[-1].path, found[-1].line)):
                        rest.setdefault(match.path, set()).add(match.line)
                    if time.monotonic() >= rest_until:
                        raise TimeoutError
                    continue
                # The last match is still followed by its own lines, but not by those before the next one.
                last = found[-1] if found else None
                if hits >= max_results and (match.is_match or last is None or match.path != last.path or match.line != last.line + 1):
                    limit = f"Only the first {_count(hits, 'match is', 'matches are')} shown"
                    rest_until = time.monotonic() + REST_SECONDS
                    if match.is_match:
                        rest[match.path] = {match.line}
                    continue
                if (
                    last is not None and match.is_match and last.is_match and (match.path, match.line) == (last.path, last.line)
                    and match.column < shown_from + MAX_GREP_LINE_CHARS // 2
                ):
                    text = last.text  # the excerpt before shows this match as well
                else:
                    text, shown_from = around(match.text, match.column, MAX_GREP_LINE_CHARS), match.column
                total_chars += len(text)
                if total_chars > room:
                    limit = f"Only the first {_count(hits, 'match is', 'matches are')} shown, at the limit of {room:,} characters"
                    rest_until = time.monotonic() + REST_SECONDS
                    if match.is_match:
                        rest[match.path] = {match.line}
                    continue
                found.append(replace(match, text=text))
                hits += match.is_match
                if hits >= max_results and not context:
                    limit = f"Only the first {_count(hits, 'match is', 'matches are')} shown"
                    rest_until = time.monotonic() + REST_SECONDS
                    continue
                if time.monotonic() >= deadline:
                    raise TimeoutError
            if limit and not files_only and not rest:
                limit = ""  # it was full with the last match there is
        except TimeoutError:
            incomplete = not limit
            rest_known = False
        finally:
            close = getattr(search, "close", None)
            if callable(close):
                close()
            close = getattr(candidates, "close", None)
            if callable(close):
                close()
        if files_only:
            paths = sorted(in_files, key=lambda path: path.value)
            matches = [
                {"path": name, "count": len(in_files[path])}
                for path, name in zip(paths, backend.display_paths(paths), strict=True) if name is not None
            ]
            fitting = 0
            for item in matches[:max_results]:
                total_chars += len(files_with_counts([item])) + 1
                if total_chars > room:
                    break
                fitting += 1
            if len(matches) > fitting:
                limit = f"{len(matches):,} files match; only the first {fitting:,} are listed"
                matches = matches[:fitting]
            as_text = {"matches": files_with_counts(matches)} if matches else {}
            limit = f"{limit}; there may be more. Narrow it with pattern, path or glob." if limit else ""
        else:
            named = [
                (match, name) for match, name in
                zip(found, backend.display_paths([match.path for match in found]), strict=True) if name is not None
            ]
            matches = [
                {"path": name, "line": match.line, "column": match.column, "text": match.text}
                for match, name in named if match.is_match
            ]
            as_text = {"matches": lines_by_file((name, match.line, match.text, match.is_match) for match, name in named)} if named else {}
            if limit:
                paths = sorted(rest, key=lambda path: path.value)
                places = [
                    (name, len(rest[path])) for path, name in zip(paths, backend.display_paths(paths), strict=True)
                    if name is not None
                ]
                limit += "." if rest_known else "; there may be more than what is listed here."
                if places:
                    limit += f" More lines match in:\n{_within(places, rest_room)}"
        data = {
            "matches": matches,
            **_outcome(
                f"The search was not finished: it was stopped after {SEARCH_SECONDS} s with "
                f"{_count(len(matches), 'match', 'matches') if matches else 'no match'} so far, and not every file was searched. "
                "Narrow it with path or glob." if incomplete else "",
                limit,
                "" if matches or incomplete or limit or now.kind != "directory" else _nothing_below(target, backend.display_path(target)),
                truncated=bool(limit), incomplete=incomplete, skips=skips,
            ),
        }
        return ToolResult.success(data, model_data={**data, **as_text})
    except Exception as e:
        return ToolResult.fail(str(e), data={"matches": []})


list_directory_tool = Tool(
    name="ls",
    roles=ALL_ROLES,
    description="List the immediate children of a known directory. Use glob to find paths recursively and grep to search file contents.",
    parameters={
        "type": "object",
        "properties": {
            "directory": {
                "type": "string",
                "description": "Directory relative to the session's current working directory (default: .)",
            },
            "include_hidden": {"type": "boolean", "default": False},
            "max_entries": {"type": "integer", "minimum": 1, "maximum": 2000, "default": 200},
        },
    },
    call=lambda args, runtime: list_directory(**args, runtime=runtime),
    access_descriptor=_describe_file_read,
    is_concurrency_safe=lambda args: True,
    required_capabilities=frozenset({"execution"}),
)

glob_tool = Tool(
    name="glob",
    roles=ALL_ROLES,
    description="Find files or directories by a glob pattern, relative to directory. Use ls for one known directory and grep for content. A note says when the result is not complete.",
    parameters={
        "type": "object",
        "properties": {
            "pattern": {"type": "string", "description": "Glob such as **/*.py or src/**/*.{ts,tsx}"},
            "directory": {"type": "string", "default": ".", "description": "Where to look, relative to the session's current working directory"},
            "include_hidden": {"type": "boolean", "default": False},
            "max_results": {"type": "integer", "minimum": 1, "maximum": 2000, "default": 200},
        },
        "required": ["pattern"],
    },
    call=lambda args, runtime: glob_files(**args, runtime=runtime),
    access_descriptor=_describe_file_read,
    is_concurrency_safe=lambda args: True,
    required_capabilities=frozenset({"execution"}),
)

grep_tool = Tool(
    name="grep",
    roles=ALL_ROLES,
    description="Search file contents with ripgrep and return the matching lines under the path of their file, each as line: text. files_only lists the files with their number of matching lines, which is much shorter: use it first when a name may be in many places. context also shows the lines around each match, as line- text, which often saves reading the file. Files that Git ignores and hidden files are left out unless path names one, binary files always. Long lines are cut around the match. A note says when the result is not complete.",
    parameters={
        "type": "object",
        "properties": {
            "pattern": {"type": "string"},
            "path": {"type": "string", "default": "."},
            "glob": {"type": "string", "description": "Optional file filter such as *.py"},
            "case_sensitive": {"type": "boolean", "default": False},
            "fixed_string": {"type": "boolean", "default": False},
            "max_results": {"type": "integer", "minimum": 1, "maximum": 2000, "default": 100},
            "context": {"type": "integer", "minimum": 0, "maximum": MAX_CONTEXT, "default": 0, "description": "Lines to show before and after each match"},
            "files_only": {"type": "boolean", "default": False},
        },
        "required": ["pattern"],
    },
    call=lambda args, runtime: grep_files(**args, runtime=runtime),
    access_descriptor=_describe_file_read,
    is_concurrency_safe=lambda args: True,
    required_capabilities=frozenset({"execution"}),
)
