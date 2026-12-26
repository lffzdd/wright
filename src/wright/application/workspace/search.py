"""File, task, content, and syntactic symbol search.

Symbol results come from language-specific definition syntax. A content
search is labeled separately and is not returned as a symbol.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
from pathlib import Path

from ...core.git import git_command
from .files import _SKIP_DIRS, PathRejected, resolve_inside

MAX_FILES = 4_000
MAX_INDEX_FILES = 20_000
MAX_MATCHES = 100
MAX_FILE_BYTES = 1_000_000
_EXTRA_SKIP_DIRS = frozenset({
    ".claude", ".codex", ".cursor", ".wright", ".pytest_cache", ".ruff_cache", ".mypy_cache",
})

# Written by tools, never by the person; a project without a .gitignore would list them.
_INSTALLED = re.compile(r"(?:^|/)(?:__pycache__|node_modules|\.venv)/")

_DEFINITION = {
    ".go": re.compile(
        r"^(?:func\s+(?:\([^)]*\)\s*)?(\w+)|type\s+(\w+)\s+(?:struct|interface))",
        re.MULTILINE,
    ),
    ".rs": re.compile(
        r"^(?:(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:fn|struct|enum|trait|type)\s+(\w+))",
        re.MULTILINE,
    ),
}
_JS = re.compile(
    r"^(?:export\s+)?(?:async\s+)?(?:function\s+(\w+)|class\s+(\w+)|(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?(?:function|\())",
    re.MULTILINE,
)


def search_files(root: Path, query: str, *, limit: int = 50) -> list[dict[str, str]]:
    """List project files whose path contains the query, or the first ``limit`` files when the query is empty.

    A file whose name starts with the query comes first, then one whose name contains it, then the rest.
    """
    needle = query.strip().lower()
    matches: list[dict[str, str]] = []
    root_resolved = root.expanduser().resolve()
    listed = _git_paths(root_resolved)
    if listed is None:
        listed = (path.relative_to(root_resolved).as_posix() for path in _iter_files(root_resolved))
    # Names first: asking the disk about every file is what takes long in a large repository.
    named = (relative for relative in listed if needle in relative.lower())
    for relative in sorted(named, key=lambda path: _name_rank(path, needle)) if needle else named:
        if not (root_resolved / relative).is_file():
            continue
        matches.append({"path": relative, "name": relative.rpartition("/")[2], "kind": "file"})
        if len(matches) >= limit:
            break
    return matches


def _name_rank(relative: str, needle: str) -> int:
    name = relative.rpartition("/")[2].lower()
    if name.startswith(needle):
        return 0
    return 1 if needle in name else 2


def search_content(root: Path, query: str, *, limit: int = 50) -> list[dict[str, object]]:
    needle = query.strip()
    if not needle:
        return []
    matches: list[dict[str, object]] = []
    root_resolved = root.expanduser().resolve()
    lowered = needle.lower()
    for path in _iter_files(root_resolved):
        if path.stat().st_size > MAX_FILE_BYTES:
            continue
        raw = path.read_bytes()
        if b"\0" in raw[:8192]:
            continue
        text = raw.decode("utf-8", errors="replace")
        for line_no, line in enumerate(text.splitlines(), start=1):
            if lowered in line.lower():
                matches.append({
                    "path": path.relative_to(root_resolved).as_posix(),
                    "line": line_no,
                    "kind": "content",
                    "text": line[:240],
                })
                if len(matches) >= limit:
                    return matches
    return matches


def search_symbols(root: Path, query: str, *, limit: int = 50) -> list[dict[str, object]]:
    """Return definition sites whose names match. This does not scan prose."""

    needle = query.strip().lower()
    if not needle:
        return []
    matches: list[dict[str, object]] = []
    root_resolved = root.expanduser().resolve()
    for path in _iter_files(root_resolved):
        if path.stat().st_size > MAX_FILE_BYTES:
            continue
        for symbol in _definitions(path):
            if needle in symbol["name"].lower():
                matches.append({
                    **symbol,
                    "path": path.relative_to(root_resolved).as_posix(),
                    "kind": "symbol",
                })
                if len(matches) >= limit:
                    return matches
    return matches


def search_tasks(sessions: list[dict[str, object]], query: str, *, limit: int = 50) -> list[dict[str, object]]:
    needle = query.strip().lower()
    if not needle:
        return []
    found: list[dict[str, object]] = []
    for item in sessions:
        label = str(item.get("user_goal") or item.get("session_label") or "")
        session_id = str(item.get("session_id") or "")
        if needle in label.lower() or needle in session_id.lower():
            found.append({
                "kind": "task",
                "session_id": session_id,
                "title": label,
                "status": item.get("status"),
                "project_root": item.get("project_root"),
            })
            if len(found) >= limit:
                break
    return found


def search_within(root: Path, relative_root: str = "") -> Path:
    return resolve_inside(root, relative_root)


def _git_paths(root: Path) -> list[str] | None:
    """Return non-ignored paths in a git checkout, installed packages and caches left out, or None outside git / on failure."""
    try:
        result = subprocess.run(
            git_command(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z"),
            check=False,
            capture_output=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return [path for path in result.stdout.decode("utf-8", errors="surrogateescape").split("\0")
            if path and not _INSTALLED.search(path)]


def _git_files(root: Path, *, limit: int) -> list[Path] | None:
    """The first ``limit`` files of a git checkout, or None outside git / on failure."""
    paths = _git_paths(root)
    if paths is None:
        return None
    files: list[Path] = []
    for rel in paths:
        candidate = root / rel
        if candidate.is_file():
            files.append(candidate)
            if len(files) >= limit:
                break
    return files


def _iter_files(root: Path, *, limit: int = MAX_FILES):
    git_listed = _git_files(root, limit=limit)
    if git_listed is not None:
        yield from git_listed
        return
    skip = _SKIP_DIRS | _EXTRA_SKIP_DIRS
    seen = 0
    for directory, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in skip]
        for name in filenames:
            seen += 1
            if seen > limit:
                return
            yield Path(directory) / name


def _normalize_candidate(root_resolved: Path, raw: str) -> str:
    text = raw.replace("\\", "/").strip()
    if not text:
        return ""
    text = text.removeprefix("file://")
    if Path(text).is_absolute():
        try:
            text = Path(text).resolve().relative_to(root_resolved).as_posix()
        except (OSError, ValueError):
            return ""
        text = "" if text == "." else text
    while text.startswith("./"):
        text = text[2:]
    return text.strip()


def _extract_context_dirs(root_resolved: Path, context_paths: list[str] | None) -> tuple[set[str], set[str]]:
    exact_files: set[str] = set()
    context_dirs: set[str] = set()
    for raw in context_paths or []:
        rel = _normalize_candidate(root_resolved, raw).rstrip("/")
        if not rel:
            continue
        try:
            target = resolve_inside(root_resolved, rel)
        except PathRejected:
            continue
        if target.is_dir():
            context_dirs.add(rel)
        elif target.is_file():
            exact_files.add(rel)
            parent = target.parent.relative_to(root_resolved).as_posix()
            context_dirs.add("" if parent == "." else parent)
        elif "/" in rel:
            context_dirs.add(rel.rsplit("/", 1)[0])
    return exact_files, context_dirs


def resolve_file_references(
    root: Path,
    candidates: list[str],
    *,
    context_paths: list[str] | None = None,
) -> dict[str, str | None]:
    """Resolve candidate file paths or bare filenames against ``root``.

    Explicit paths are verified directly with ``resolve_inside``. Bare filenames
    are matched against git-respecting workspace files and disambiguated using
    ``context_paths`` (recently accessed files and listed directories).
    """
    root_resolved = root.expanduser().resolve()
    resolved: dict[str, str | None] = {}
    bare_candidates: list[tuple[str, str]] = []

    for raw in candidates:
        if raw in resolved:
            continue
        norm = _normalize_candidate(root_resolved, raw)
        if not norm or norm.endswith("/"):
            resolved[raw] = None
            continue
        # An address from the top, unlike a name in passing, which several files may have.
        from_the_top = raw.startswith(("./", "/", "file://")) or Path(raw).is_absolute()
        if from_the_top and (root_resolved / norm).is_file() and "/" not in norm:
            resolved[raw] = norm
        elif "/" in norm:
            try:
                target = resolve_inside(root_resolved, norm)
            except PathRejected:
                resolved[raw] = None
                continue
            if target.is_file():
                resolved[raw] = target.relative_to(root_resolved).as_posix()
            else:
                resolved[raw] = None
        else:
            bare_candidates.append((raw, norm))

    if not bare_candidates:
        return resolved

    by_basename: dict[str, list[str]] = {}
    for path in _iter_files(root_resolved, limit=MAX_INDEX_FILES):
        rel = path.relative_to(root_resolved).as_posix()
        by_basename.setdefault(path.name, []).append(rel)

    context_files, context_dirs = _extract_context_dirs(root_resolved, context_paths)

    for raw, basename in bare_candidates:
        matches = by_basename.get(basename, [])
        if len(matches) == 1:
            resolved[raw] = matches[0]
            continue
        if len(matches) > 1:
            direct = [m for m in matches if m in context_files]
            if len(direct) == 1:
                resolved[raw] = direct[0]
                continue
            in_ctx_dir = [
                m for m in matches
                if (m.rsplit("/", 1)[0] if "/" in m else "") in context_dirs
            ]
            if len(in_ctx_dir) == 1:
                resolved[raw] = in_ctx_dir[0]
                continue
            # Also match descendants under a listed directory (e.g. `List web` -> `web/src/App.tsx`).
            under_ctx_dir = [
                m for m in matches
                if any(d and m.startswith(f"{d}/") for d in context_dirs)
            ]
            if len(under_ctx_dir) == 1:
                resolved[raw] = under_ctx_dir[0]
                continue
        # Git leaves out ignored files, such as results.
        resolved[raw] = basename if not matches and (root_resolved / basename).is_file() else None

    return resolved


def _definitions(path: Path) -> list[dict[str, object]]:
    suffix = path.suffix.lower()
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return []
    if suffix == ".py":
        return _python_definitions(text)
    if suffix in {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}:
        return _pattern_definitions(text, _JS)
    pattern = _DEFINITION.get(suffix)
    if pattern is None:
        return []
    return _pattern_definitions(text, pattern)


def _python_definitions(text: str) -> list[dict[str, object]]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    found: list[dict[str, object]] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            kind = "class" if isinstance(node, ast.ClassDef) else "function"
            found.append({"name": node.name, "symbol_kind": kind, "line": node.lineno})
    return found


def _pattern_definitions(text: str, pattern: re.Pattern[str]) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    for match in pattern.finditer(text):
        name = next((group for group in match.groups() if group), "")
        if not name:
            continue
        line = text.count("\n", 0, match.start()) + 1
        header = match.group(0)
        if header.lstrip().startswith(("class ", "export class", "type ", "struct ", "enum ", "trait ")):
            symbol_kind = "type"
        else:
            symbol_kind = "function"
        found.append({"name": name, "symbol_kind": symbol_kind, "line": line})
    return found


__all__ = [
    "resolve_file_references",
    "search_content",
    "search_files",
    "search_symbols",
    "search_tasks",
    "search_within",
]
