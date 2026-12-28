"""Read-only git facts for one execution root.

The process cwd is not changed. A directory that is not a git checkout
reports that fact instead of a fabricated branch.
"""

from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path

from ...core.git import git_command, git_dir

logger = logging.getLogger(__name__)

# Past this the count is reported as unknown; the page keeps working meanwhile.
STATUS_TIMEOUT = 10.0


def summarize_git(root: Path) -> dict[str, object]:
    """The branch at ``root`` and how many files under it have uncommitted changes.

    ``uncommitted_count`` is ``None`` when Git did not answer (an error, or longer
    than ``STATUS_TIMEOUT``), so a failure is never shown as a clean checkout.
    """
    resolved = root.expanduser().resolve()
    found = git_dir(resolved)
    unknown = {"git": found is not None, "branch": current_branch(resolved), "uncommitted_count": None, "dirty": None}
    if found is None:
        return unknown
    try:
        prefix = _git(resolved, "rev-parse", "--show-prefix").rstrip(b"\n")
        status = _git(resolved, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("git_status_unavailable root=%s reason=%s", resolved, type(exc).__name__)
        return unknown
    entries = iter(status.split(b"\0"))
    count = 0
    for entry in entries:
        if not entry:
            continue
        # A rename lists its old path next; moving a file out of ``root`` is a change in it too.
        paths = [entry[3:], *([next(entries, b"")] if entry[:1] in {b"R", b"C"} else [])]
        if any(path.startswith(prefix) for path in paths):
            count += 1
    return {**unknown, "uncommitted_count": count, "dirty": bool(count)}


def changed_files(root: Path, limit: int = 40) -> tuple[str, ...]:
    """Tracked files with uncommitted changes; none when Git does not say."""
    try:
        listed = _git(root.expanduser().resolve(), "diff", "--name-only", "-z", "HEAD")
    except (OSError, subprocess.SubprocessError):
        return ()
    return tuple(name for name in listed.decode("utf-8", "replace").split("\0") if name)[:limit]


def current_branch(root: Path) -> str | None:
    """The checked-out branch, even before its first commit; ``HEAD`` when detached; None outside git.

    Read from the HEAD file rather than by running git, so starting a session
    does not wait on a subprocess.
    """
    path = root.expanduser().resolve()
    for folder in (path, *path.parents):
        marker = folder / ".git"
        try:
            if marker.is_dir():
                gitdir = marker
            elif marker.is_file():
                pointer = marker.read_text(encoding="utf-8").strip()
                if not pointer.startswith("gitdir:"):
                    return None
                gitdir = Path(pointer.removeprefix("gitdir:").strip())
                gitdir = gitdir if gitdir.is_absolute() else folder / gitdir
            else:
                continue
            head = (gitdir / "HEAD").read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            return None
        if head.startswith("ref: refs/heads/"):
            return head.removeprefix("ref: refs/heads/")
        return "HEAD" if head else None
    return None


def _git(root: Path, *args: str) -> bytes:
    # Reading status must not take the index lock: the agent may be committing at the same moment.
    environment = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        environment.pop(key, None)
    return subprocess.run(
        git_command(root, *args), check=True, capture_output=True, env=environment, timeout=STATUS_TIMEOUT,
    ).stdout


__all__ = ["changed_files", "current_branch", "summarize_git"]
