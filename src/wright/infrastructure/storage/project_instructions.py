"""Standing instructions for agents, read from AGENTS.md files.

Many projects have only the CLAUDE.md of Claude Code. A directory without an
AGENTS.md is read from that instead; with both, AGENTS.md alone counts, because
the other usually repeats it or points to it. What one person adds for
themselves, in ``AGENTS.local.md`` or ``CLAUDE.local.md``, comes on top, and so
do the rules in ``.claude/rules``.
"""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path

from ...core.git import git_command
from ...core.paths import user_instructions_path
from .instruction_files import MAX_FILE_CHARS, InstructionReader, Source

PROJECT_INSTRUCTIONS_FILE = "AGENTS.md"
# What a directory's instructions may be called; the first that says something counts.
_NAMES = (PROJECT_INSTRUCTIONS_FILE, "CLAUDE.md", ".claude/CLAUDE.md")
_LOCAL_NAMES = ("AGENTS.local.md", "CLAUDE.local.md")
_RULES = ".claude/rules"
# A long file is cut here, so one project cannot crowd out the rest of the context.
MAX_PROJECT_INSTRUCTIONS_CHARS = MAX_FILE_CHARS
MAX_NESTED_INSTRUCTIONS = 30


class ProjectInstructions:
    """What ``read_project_instructions`` says, read again only when one of the files has changed.

    An unchanged text keeps the provider's prompt cache, and looking costs a
    few file dates, so it can be asked for at every turn.
    """

    def __init__(self) -> None:
        self._known: dict[Path, tuple[InstructionReader, str]] = {}
        self._lock = threading.Lock()

    def __call__(self, root: Path) -> str:
        root = Path(root)
        with self._lock:
            known = self._known.get(root)
        if known is not None and not known[0].changed():
            return known[1]
        reader = _reader(root)
        text = _read(root, reader)
        with self._lock:
            self._known[root] = (reader, text)
        return text


def read_project_instructions(root: Path | None) -> str:
    """The user's own instructions, then the project's, the most specific last; "" when there are none.

    The project's are those of ``root`` and, when it lies inside a Git
    repository, of the directories above it. Those in subdirectories, and rules
    for certain paths, are only named: most tasks never touch their files, and
    the agent can read them when one does.
    """
    return _read(Path(root), _reader(Path(root))) if root is not None else ""


def instruction_sources(root: Path | None) -> list[tuple[str, bool, str]]:
    """The files that apply, in order: the path, whether it is the user's own for every project, and its text."""
    if root is None:
        return []
    root = Path(root)
    personal, found, _partial = _sources(root, _reader(root))
    return [*((path, True, text) for path, text in personal), *((path, False, text) for path, text in found)]


def read_user_instructions() -> str:
    """Only what the user wrote for every project."""
    return _joined(_reader(Path.home()).file(user_instructions_path(), personal=True))


def read_repository_instructions(root: Path) -> str:
    """Only what the repository says, the most specific last."""
    root = Path(root)
    reader = _reader(root)
    found = [source for folder in (*_enclosing_directories(root), root) for source in _of_directory(folder, reader)[0]]
    return "\n\n".join(text for _source, text in found)


def _reader(root: Path) -> InstructionReader:
    return InstructionReader(next(iter(_enclosing_directories(root)), root))


def _read(root: Path, reader: InstructionReader) -> str:
    own, found, partial = _sources(root, reader)
    personal = [(f"{source} (the user's own instructions for every project)", text) for source, text in own]
    # The project's own file needs no word on where it is from when it is all there is.
    if not personal and [source for source, _text in found] in ([str(root / name)] for name in _NAMES):
        text = found[0][1]
    else:
        text = _joined([*personal, *found])
    return "\n\n".join(part for part in (text, _nested_pointer(root), _rules_pointer(root, partial)) if part)


def _sources(root: Path, reader: InstructionReader) -> tuple[list[Source], list[Source], list[tuple[str, Path]]]:
    """The user's own, the project's, and the rules for certain paths."""
    personal = reader.file(user_instructions_path(), personal=True)
    found: list[Source] = []
    partial: list[tuple[str, Path]] = []
    for folder in (*_enclosing_directories(root), root):
        texts, rules = _of_directory(folder, reader)
        found += texts
        partial += rules
    return personal, found, partial


def _joined(sources: list[Source]) -> str:
    return "\n\n".join(f"[From {source}]\n{text}" for source, text in sources)


def _of_directory(folder: Path, reader: InstructionReader) -> tuple[list[Source], list[tuple[str, Path]]]:
    """What a directory's files say, and its rules for certain paths."""
    shared = next((found for name in _NAMES if (found := reader.file(folder / name))), [])
    rules, partial = reader.rules(folder / _RULES)
    local = next((found for name in _LOCAL_NAMES if (found := reader.file(folder / name))), [])
    return [*shared, *rules, *local], partial


def _nested_pointer(root: Path) -> str:
    nested = _nested_instructions(root)
    if not nested:
        return ""
    lines = [f"- {path}" for path in nested[:MAX_NESTED_INSTRUCTIONS]]
    if len(nested) > MAX_NESTED_INSTRUCTIONS:
        lines.append(f"- and {len(nested) - MAX_NESTED_INSTRUCTIONS} more")
    return (
        "Some directories have instructions of their own. Before you change files in one of "
        "them, read its file; for that directory it wins over the instructions above.\n"
    ) + "\n".join(lines)


def _rules_pointer(root: Path, rules: list[tuple[str, Path]]) -> str:
    if not rules:
        return ""
    lines = [
        f"- {path.relative_to(root).as_posix() if path.is_relative_to(root) else path}" + (f": {patterns}" if patterns else "")
        for patterns, path in rules
    ]
    return "Some rules are for certain files only. Before you change a file that matches, read them.\n" + "\n".join(lines)


def _enclosing_directories(root: Path) -> list[Path]:
    """The directories above ``root`` up to its repository's top, outermost first."""
    root = root.resolve()
    above: list[Path] = []
    for folder in (root, *root.parents):
        if (folder / ".git").exists():
            return [folder, *above[:0:-1]] if above else []
        above.append(folder)
    return []


def _nested_instructions(root: Path) -> list[str]:
    """Paths in subdirectories that Git does not ignore; none outside a Git repository."""
    try:
        listed = subprocess.run(
            git_command(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard",
                        "--", *(f":(glob)**/{name}" for name in _NAMES)),
            capture_output=True, check=True, timeout=5,
        ).stdout.decode("utf-8", errors="replace").split("\0")
    except (OSError, subprocess.SubprocessError):
        return []
    # A name with control characters could pass for lines of the prompt.
    found: dict[str, dict[str, str]] = {}
    for path in listed:
        name = next((name for name in reversed(_NAMES) if ("/" + path).endswith("/" + name)), "")
        # That of the project itself is given in full.
        if name and path != name and path.isprintable() and (root / path).is_file():
            found.setdefault(path.removesuffix("/" + name), {})[name] = path
    return sorted(next(names[name] for name in _NAMES if name in names) for names in found.values())


__all__ = [
    "MAX_NESTED_INSTRUCTIONS",
    "MAX_PROJECT_INSTRUCTIONS_CHARS",
    "PROJECT_INSTRUCTIONS_FILE",
    "ProjectInstructions",
    "instruction_sources",
    "read_project_instructions",
    "read_repository_instructions",
    "read_user_instructions",
]
