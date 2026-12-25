"""One instruction file with the files it imports, and the rules of a ``.claude/rules`` folder.

The format is the one of Claude Code: ``@path`` outside code imports a file,
relative to the file that says so, and HTML comments are notes for people.

A repository may come from anyone, and what is read here goes to the model
unasked. So a project's files import only from inside the repository, and
nothing that holds credentials is read at all.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from ...domain.policy.permission.credentials import credential_paths, is_env_file
from .frontmatter import FrontmatterError, parse_frontmatter

MAX_FILE_CHARS = 20_000
# Imports and rules together. What does not fit is named, so the agent can read it.
MAX_IMPORTED_CHARS = 40_000
MAX_IMPORT_DEPTH = 4
MAX_RULES = 50

_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")
_CODE_SPAN = re.compile(r"(`+)(?!`).*?(?<!`)\1(?!`)")
_IMPORT = re.compile(r"(?<!\S)@((?:\\ |[^\s\\`\"'])+)")

Source = tuple[str, str]  # where a text is from, and the text


class InstructionReader:
    """Reads the instruction files of one project once each, and knows when one of them has changed."""

    def __init__(self, top: Path) -> None:
        self._top = top.resolve()
        self._left = MAX_IMPORTED_CHARS
        self._included: set[Path] = set()
        self._stamps: dict[Path, tuple[int, int] | None] = {}
        self._credentials = credential_paths(Path.home(), os.environ)

    def changed(self) -> bool:
        """Whether a file that was read, or looked for, is different now."""
        return any(_stamp(path) != stamp for path, stamp in self._stamps.items())

    def file(self, path: Path, *, personal: bool = False) -> list[Source]:
        """The file after the files it imports, so that its own words win. Empty when it says nothing.

        A ``personal`` file is the user's own and may import from anywhere.
        """
        text = self._text(path)
        if not text or path.resolve() in self._included:
            return []
        self._included.add(path.resolve())
        return self._with_imports(path, text, personal, 1)

    def rules(self, folder: Path) -> tuple[list[Source], list[tuple[str, Path]]]:
        """The rules for the whole project, and the files with rules for some paths only."""
        whole: list[Source] = []
        partial: list[tuple[str, Path]] = []
        for path in self._rule_files(folder):
            text = self._text(path) if self._is_allowed(path, personal=False) else ""
            if not text or path.resolve() in self._included:
                continue
            self._included.add(path.resolve())
            patterns, body = _split_rule(text)
            if patterns:
                partial.append((patterns, path))
            elif body and self._fits(body):
                whole.extend(self._with_imports(path, body, False, 1))
            elif body:
                partial.append(("", path))
        return whole, partial

    def _with_imports(self, path: Path, text: str, personal: bool, depth: int) -> list[Source]:
        body, names = _scan(text)
        imported: list[Source] = []
        notes = []
        for name in names if depth <= MAX_IMPORT_DEPTH else ():
            target = _target(path, name)
            if target is None:
                continue
            if not self._is_allowed(target, personal=personal):
                notes.append(f"[{name} was not included: it is outside the project or may hold credentials]")
                continue
            if target.resolve() in self._included:
                continue
            content = self._text(target)
            if not content:
                continue
            if not self._fits(content):
                notes.append(f"[{name} was not included: these files are long. Read it when the task needs it]")
                continue
            self._included.add(target.resolve())
            imported.extend(self._with_imports(target, content, personal, depth + 1))
        own = "\n\n".join(part for part in (body, "\n".join(notes)) if part)
        return [*imported, (str(path), own)] if own else imported

    def _fits(self, text: str) -> bool:
        if len(text) > self._left:
            return False
        self._left -= len(text)
        return True

    def _is_allowed(self, path: Path, *, personal: bool) -> bool:
        return personal or (path.resolve().is_relative_to(self._top) and not self._is_secret(path))

    def _is_secret(self, path: Path) -> bool:
        real = path.resolve()
        return is_env_file(real.name) or any(real.is_relative_to(place) for place in self._credentials)

    def _rule_files(self, folder: Path) -> list[Path]:
        self._stamps[folder] = _stamp(folder)
        try:
            found = sorted(folder.rglob("*"))
        except OSError:
            return []
        for path in found:
            if path.is_dir():
                self._stamps[path] = _stamp(path)
        return [path for path in found if path.suffix == ".md" and str(path).isprintable()][:MAX_RULES]

    def _text(self, path: Path) -> str:
        self._stamps[path] = _stamp(path)
        try:
            if not path.is_file() or self._is_secret(path):
                return ""
            with path.open("rb") as handle:
                data = handle.read(MAX_FILE_CHARS * 4 + 4)  # no character is longer than four bytes
        except (OSError, RuntimeError):
            return ""
        text = data.decode("utf-8-sig", errors="replace").strip()
        if "\0" in text:
            return ""
        if len(text) > MAX_FILE_CHARS:
            text = text[:MAX_FILE_CHARS].rstrip() + f"\n\n[{path.name} was cut here]"
        return text


def _stamp(path: Path) -> tuple[int, int] | None:
    try:
        found = path.stat()
    except (OSError, ValueError):
        return None
    return found.st_mtime_ns, found.st_size


def _target(source: Path, name: str) -> Path | None:
    """The file that ``@name`` stands for; None when it is a person, a package or the like."""
    name = name.replace("\\ ", " ")
    for candidate in dict.fromkeys((name, name.rstrip(".,;:!?)"))):
        try:
            path = source.parent / Path(candidate).expanduser()
            if candidate and path.is_file():
                return path
        except (OSError, RuntimeError, ValueError):
            continue
    return None


def _scan(text: str) -> tuple[str, list[str]]:
    """``text`` without its HTML comments, and the names it imports. Code is left alone."""
    kept: list[str] = []
    names: list[str] = []
    lines = text.splitlines()
    fence = ""
    index = 0
    while index < len(lines):
        line = lines[index]
        index += 1
        mark = _FENCE.match(line)
        if fence:
            if mark and mark[1].startswith(fence) and not line.strip().strip(fence[0]):
                fence = ""
        elif mark:
            fence = mark[1]
        elif line.lstrip().startswith("<!--"):
            end = next((at for at in range(index - 1, len(lines)) if "-->" in lines[at]), None)
            if end is not None:
                index = end + 1
                line = lines[end].split("-->", 1)[1]
                if not line.strip():
                    continue
        if not fence and not mark:
            names.extend(_IMPORT.findall(_CODE_SPAN.sub(" ", line)))
        kept.append(line)
    return "\n".join(kept).strip(), names


def _split_rule(text: str) -> tuple[str, str]:
    """The patterns that a rule file is for, as one line, and its text."""
    try:
        head, body = parse_frontmatter(text)
    except FrontmatterError:
        return "", text
    paths = head.get("paths")
    patterns = ", ".join(str(item) for item in paths) if isinstance(paths, list) else str(paths or "")
    return patterns[:300] if patterns.isprintable() else "", body.strip()


__all__ = ["MAX_FILE_CHARS", "MAX_IMPORTED_CHARS", "InstructionReader", "Source"]
