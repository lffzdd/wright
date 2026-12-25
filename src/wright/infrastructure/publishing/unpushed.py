"""Read what a push would send, for the check that looks for private memory in it."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from ...core.git import git_command
from ...domain.model.memory import Push, UnpushedCommits

# More than anyone writes between two pushes. The rest of a larger one, such as
# the first push of an imported project, is not read.
MAX_TEXT = 2_000_000
_TIMEOUT = 20


def read_unpushed(folder: Path, push: Push) -> UnpushedCommits:
    """Messages and added lines of the commits no remote-tracking branch has."""
    revisions = [name for name in push.revisions if name.startswith("--") or _known(folder, name)]
    if not revisions and _known(folder, "HEAD"):
        revisions = ["HEAD"]
    messages = files = ""
    if revisions:
        # The separate end of options keeps a branch from being read as a file.
        selection = (*revisions, "--not", "--remotes", "--")
        messages = _git(folder, "log", "--no-show-signature", "--format=%B", *selection)
        # A merge is compared with all its parents: what differs from each was written in it.
        files = _changes(folder, "log", "--cc", "--no-show-signature", "--format=", *selection)
    if push.uncommitted or not revisions:
        files += _uncommitted(folder)
    return UnpushedCommits(messages, files)


def _uncommitted(folder: Path) -> str:
    text = ""
    if _known(folder, "HEAD"):
        text = _changes(folder, "diff", "HEAD", "--")
        names = _git(folder, "ls-files", "--others", "--exclude-standard", "-z", "--full-name", ":/")
    else:
        names = _git(folder, "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--full-name", ":/")
    top = Path(_git(folder, "rev-parse", "--show-toplevel").rstrip("\n"))
    for name in filter(None, names.split("\0")):
        if len(text) >= MAX_TEXT:
            break
        text += f"\n{name}\n{_file_text(top / name)}"
    return text


def _file_text(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        return ""
    with path.open("rb") as file:
        data = file.read(MAX_TEXT)
    return "" if b"\0" in data else data.decode("utf-8", errors="replace")


def _changes(folder: Path, command: str, *args: str) -> str:
    """Names of the files a comparison leaves behind, then the lines it adds."""
    # A patch quotes unusual names, so they are asked for separately.
    names = _git(folder, command, "--name-only", "-z", "--diff-filter=d", *args)
    patch = _git(
        folder, command, "--patch", "--no-color", "--no-ext-diff", "--no-textconv", "--unified=0", *args,
    )
    return names.replace("\0", "\n") + _added(patch)


def _added(patch: str) -> str:
    """Added lines without file headers; in the patch of a merge, those that no parent has."""
    added = []
    marks = ""  # one per parent, empty outside the changed lines of a file
    for line in patch.split("\n"):
        if line.startswith("diff "):
            marks = ""
        elif line.startswith("@@"):
            marks = "+" * (len(line) - len(line.lstrip("@")) - 1)
        elif marks and line.startswith(marks):
            added.append(line[len(marks):])
    return "\n".join(added)


def _known(folder: Path, revision: str) -> bool:
    return _run(folder, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{revision}^{{commit}}").returncode == 0


def _git(folder: Path, *args: str) -> str:
    result = _run(folder, *args)
    if result.returncode != 0:
        raise OSError(f"git {args[0]} failed")
    return result.stdout[:MAX_TEXT].decode("utf-8", errors="replace")


def _run(folder: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    if not folder.is_dir():
        raise OSError("no such folder")
    try:
        return subprocess.run(
            git_command(folder, *args), capture_output=True, check=False, timeout=_TIMEOUT, stdin=subprocess.DEVNULL,
            # Reading must neither write to the repository nor fetch missing objects.
            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"},
        )
    except subprocess.TimeoutExpired as exc:
        raise OSError("git took too long") from exc


__all__ = ["MAX_TEXT", "read_unpushed"]
