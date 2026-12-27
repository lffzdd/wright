"""Bring the ignored files a project needs, such as ``.env``, into a new worktree.

``.worktreeinclude`` in the project root names them in ``.gitignore`` syntax,
the same file Claude Code and Codex read. Only files that Git ignores are
copied: tracked ones are in the worktree already, and an untracked one that is
not ignored is somebody's unfinished work.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

from ...core.git import git_command
from ...core.logger import get_logger

logger = get_logger(__name__)

INCLUDE_FILE = ".worktreeinclude"
_BATCH = 200


def include_patterns(project_root: Path) -> list[str]:
    try:
        lines = (project_root / INCLUDE_FILE).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    return [line.strip() for line in lines if line.strip() and not line.strip().startswith("#")]


def included_files(project_root: Path) -> list[str]:
    """The files to copy, as paths from the project root."""
    patterns = include_patterns(project_root)
    if not patterns:
        return []
    # Folders that are ignored as a whole come as one entry, so node_modules is not walked for nothing.
    ignored = _list(project_root, "--exclude-standard", "--directory")
    wanted = [entry for entry in ignored if not entry.endswith("/") or any(_reaches(p, entry) for p in patterns)]
    found: list[str] = []
    for start in range(0, len(wanted), _BATCH):
        found += _list(project_root, f"--exclude-from={project_root / INCLUDE_FILE}", "--", *wanted[start:start + _BATCH])
    return sorted(dict.fromkeys(entry for entry in found if not entry.endswith("/")))


def copy_included(project_root: Path, worktree: Path) -> list[str]:
    """Copy them, and return what was copied. A file that cannot be copied is left out, never the worktree."""
    copied = []
    root = worktree.resolve()
    for name in included_files(project_root):
        source, target = project_root / name, root / name
        try:
            # A link could point anywhere, and so could a folder that the branch has as one.
            if source.is_symlink() or not source.is_file() or target.exists() or target.is_symlink():
                continue
            if not target.parent.resolve().is_relative_to(root):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        except OSError as exc:
            logger.warning("%s was not copied to the worktree: %s", name, exc)
            continue
        copied.append(name)
    return copied


def _list(root: Path, *options: str) -> list[str]:
    result = subprocess.run(
        git_command(root, "ls-files", "--others", "--ignored", "-z", *options, flags=("--literal-pathspecs",)),
        capture_output=True, check=False,
    )
    if result.returncode != 0:
        logger.warning("ignored files could not be listed: %s", result.stderr.decode("utf-8", "replace").strip())
        return []
    return [entry for entry in result.stdout.decode("utf-8", "surrogateescape").split("\0") if entry]


def _reaches(pattern: str, folder: str) -> bool:
    """Whether a pattern names this ignored folder or something in it. One that fits any folder does not."""
    path = folder.rstrip("/")
    named = pattern.lstrip("!").strip("/")
    named = named.removeprefix("**/")
    if "/" not in named:
        return PurePosixPath(path).match(named)
    fixed = re.split(r"[*?\[]", named, maxsplit=1)[0]
    return named.startswith(folder) or PurePosixPath(path).match(named) or (
        fixed != named and "/" in fixed and folder.startswith(fixed)
    )


def write_patterns(project_root: Path, patterns: Sequence[str]) -> None:
    """Replace the patterns and keep the comments above them. None left removes the file."""
    path = project_root / INCLUDE_FILE
    if not patterns:
        path.unlink(missing_ok=True)
        return
    comments = [line for line in path.read_text(encoding="utf-8").splitlines() if line.lstrip().startswith("#")] if path.is_file() else []
    path.write_text("\n".join([*comments, *patterns]) + "\n", encoding="utf-8")


__all__ = ["INCLUDE_FILE", "copy_included", "include_patterns", "included_files", "write_patterns"]
