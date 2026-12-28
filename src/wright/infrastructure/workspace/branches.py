"""The branches of a project, and changing which one its checkout has."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from ...common.errors import coded
from ...core.git import git_command, git_dir, head_branch
from ...domain.model.workspace.worktree import WorktreeError

MAX_BRANCHES = 200
# While one of these is there, the index and HEAD belong to an operation that is not over.
MIDWAY = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply", "BISECT_LOG")
_FIELDS = "%(refname)%09%(symref)%09%(committerdate:unix)%09%(worktreepath)"
_IN_THE_WAY = re.compile(r"^\t(.+)$", re.MULTILINE)
_MAX_NAMED = 5


def list_branches(root: Path) -> list[dict[str, object]]:
    """The most recently used first, the current one before them. ``elsewhere`` is another directory that has it."""
    current = head_branch(root)
    listed = _run(
        root, "for-each-ref", "--sort=-committerdate", f"--count={MAX_BRANCHES}", f"--format={_FIELDS}", "refs/heads", "refs/remotes",
    ).stdout
    found: list[dict[str, object]] = []
    for line in listed.splitlines():
        ref, points_to, when, path = [*line.split("\t", 3), "", "", ""][:4]
        if points_to:  # origin/HEAD, which names another branch of the list
            continue
        remote = ref.startswith("refs/remotes/")
        name = ref.removeprefix("refs/remotes/" if remote else "refs/heads/")
        here = not remote and name == current
        found.append({
            "name": name, "remote": remote, "current": here, "used_at": int(when) if when.isdigit() else None,
            "elsewhere": "" if here else path,
        })
    return sorted(found, key=lambda item: not item["current"])


def switch_branch(root: Path, branch: str, *, create: bool = False) -> str:
    """Check out ``branch``, or a new one of that name from here. Git takes uncommitted work along, or refuses.

    A remote branch becomes a local one that follows it. Returns the name of the branch that is there now.
    """
    own = git_dir(root)
    if own is None:
        raise WorktreeError("the project is not a git repository")
    if any((own / name).exists() for name in MIDWAY):
        raise coded(WorktreeError(f"a merge or rebase is not finished in {root}"), "error.move_midway", path=root)
    if create:
        return _create(root, branch.strip())
    if _exists(root, f"refs/heads/{branch}"):
        _switch(root, branch, branch)
    elif _exists(root, f"refs/remotes/{branch}"):
        local = branch.partition("/")[2]
        _switch(root, local, *([local] if _exists(root, f"refs/heads/{local}") else ["--track", branch]))
    else:
        raise coded(WorktreeError(f"no branch named {branch}"), "error.no_such_branch", branch=branch)
    return head_branch(root) or branch


def _create(root: Path, name: str) -> str:
    if name.startswith("-") or _run(root, "check-ref-format", f"refs/heads/{name}").returncode != 0:
        raise coded(WorktreeError(f"{name!r} cannot be the name of a branch"), "error.branch_name", branch=name)
    if _exists(root, f"refs/heads/{name}"):
        raise coded(WorktreeError(f"a branch named {name} exists already"), "error.branch_exists", branch=name)
    _switch(root, name, "--create", name)
    return name


def _exists(root: Path, ref: str) -> bool:
    return _run(root, "show-ref", "--verify", "--quiet", ref).returncode == 0


def _switch(root: Path, name: str, *how: str) -> None:
    result = _run(root, "switch", "--no-guess", *how)
    if result.returncode == 0:
        return
    said = (result.stderr or result.stdout).strip()
    if "would be overwritten" in said:
        files = _IN_THE_WAY.findall(said)
        named = ", ".join(files[:_MAX_NAMED]) + (" …" if len(files) > _MAX_NAMED else "")
        raise coded(
            WorktreeError(f"switching to {name} would overwrite uncommitted changes in {named}"),
            "error.switch_conflict", branch=name, files=named,
        )
    raise coded(WorktreeError(said or f"git could not switch to {name}"), "error.switch_refused", branch=name, reason=said)


def _run(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        git_command(root, *args), check=False, capture_output=True, text=True, encoding="utf-8", errors="surrogateescape",
        env={**os.environ, "LC_ALL": "C"},
    )


__all__ = ["MIDWAY", "list_branches", "switch_branch"]
