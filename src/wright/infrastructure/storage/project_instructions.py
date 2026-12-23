"""Standing instructions for agents, read from AGENTS.md files."""

from __future__ import annotations

import subprocess
from pathlib import Path

from ...core.git import git_command
from ...core.paths import user_instructions_path

PROJECT_INSTRUCTIONS_FILE = "AGENTS.md"
# A long file is cut here, so one project cannot crowd out the rest of the context.
MAX_PROJECT_INSTRUCTIONS_CHARS = 20_000
MAX_NESTED_INSTRUCTIONS = 30


def read_project_instructions(root: Path | None) -> str:
    """The user's own instructions, then the project's, the most specific last; "" when there are none.

    The project's are the ``AGENTS.md`` of ``root`` and, when it lies inside a
    Git repository, of the directories above it. Those in subdirectories are
    only named: most tasks never touch their directory, and the agent can read
    them when one does.
    """
    if root is None:
        return ""
    root = Path(root)
    parts = [
        (f"the user's own instructions for every project ({user_instructions_path()})", _read(user_instructions_path())),
        *((str(folder / PROJECT_INSTRUCTIONS_FILE), _read(folder / PROJECT_INSTRUCTIONS_FILE))
          for folder in _enclosing_directories(root)),
    ]
    own = _read(root / PROJECT_INSTRUCTIONS_FILE)
    parts = [(source, text) for source, text in parts if text]
    if parts and own:
        parts.append((str(root / PROJECT_INSTRUCTIONS_FILE), own))
    # A project with a single file needs no word on where it is from.
    text = "\n\n".join(f"[From {source}]\n{text}" for source, text in parts) or own
    nested = _nested_instructions(root)
    if not nested:
        return text
    lines = [f"- {path}" for path in nested[:MAX_NESTED_INSTRUCTIONS]]
    if len(nested) > MAX_NESTED_INSTRUCTIONS:
        lines.append(f"- and {len(nested) - MAX_NESTED_INSTRUCTIONS} more")
    pointer = (
        "Some directories have their own AGENTS.md. Before you change files in one of "
        "them, read its AGENTS.md; for that directory it wins over the instructions above.\n"
    )
    return "\n\n".join(part for part in (text, pointer + "\n".join(lines)) if part)


def read_user_instructions() -> str:
    """Only what the user wrote for every project."""
    return _read(user_instructions_path())


def read_repository_instructions(root: Path) -> str:
    """Only what the repository says, the most specific last."""
    root = Path(root)
    texts = [_read(folder / PROJECT_INSTRUCTIONS_FILE) for folder in (*_enclosing_directories(root), root)]
    return "\n\n".join(text for text in texts if text)


def _read(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    if len(text) > MAX_PROJECT_INSTRUCTIONS_CHARS:
        text = text[:MAX_PROJECT_INSTRUCTIONS_CHARS].rstrip() + f"\n\n[{PROJECT_INSTRUCTIONS_FILE} was cut here]"
    return text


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
                        "--", f":(glob)**/{PROJECT_INSTRUCTIONS_FILE}"),
            capture_output=True, check=True, timeout=5,
        ).stdout.decode("utf-8", errors="replace").split("\0")
    except (OSError, subprocess.SubprocessError):
        return []
    # A name with control characters could pass for lines of the prompt.
    return sorted({path for path in listed if "/" in path and path.isprintable() and (root / path).is_file()})


__all__ = [
    "MAX_NESTED_INSTRUCTIONS",
    "MAX_PROJECT_INSTRUCTIONS_CHARS",
    "PROJECT_INSTRUCTIONS_FILE",
    "read_project_instructions",
    "read_repository_instructions",
    "read_user_instructions",
]
