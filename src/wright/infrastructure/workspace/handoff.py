"""Move a session's branch and its uncommitted work between the project checkout and a worktree.

Git allows a branch in one checkout at a time, so the branch itself moves. The
uncommitted work goes along as a commit of the shape ``git stash`` makes: what
is staged stays staged. It is kept under ``refs/wright/moved/<session>`` until
the next move, and every step has its opposite, so a move that fails halfway
leaves both directories as they were.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from ...common.errors import coded
from ...core.git import git_command, git_dir, head_branch
from ...core.logger import get_logger
from ...domain.model.workspace.project import ProjectContext
from ...domain.model.workspace.worktree import WorktreeError

logger = get_logger(__name__)

_IDENTITY = {
    f"GIT_{role}_{field}": value
    for role in ("AUTHOR", "COMMITTER") for field, value in (("NAME", "Wright"), ("EMAIL", "wright@localhost"))
}
# While one of these is there, the index and HEAD belong to an operation that is not over.
_MIDWAY = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply", "BISECT_LOG")

# How the next worktrees are made ready, often not committed yet: no session takes that along.
_OF_THE_PROJECT = (".worktreeinclude", ".wright/worktrees.json")


def to_checkout(project: Path, context: ProjectContext) -> ProjectContext:
    """Bring the branch of a worktree, and what is not committed there, to the project checkout.

    The worktree stays behind without them, with what is installed in it, for the way back.
    """
    worktree, branch = context.execution_root, str(context.branch_name)
    _require_settled(project)
    _require_clean(project, new_files=False)
    others = _untracked(project)
    before = head_branch(project) or _git(project, "rev-parse", "HEAD")
    work = _keep(worktree, branch)
    with _undoing() as undo:
        if work:
            _clear(worktree, work)
            undo(lambda: _apply(worktree, work))
        _git(worktree, "switch", "--detach")
        undo(lambda: _git(worktree, "switch", branch))
        _git(project, "switch", branch)
        undo(lambda: _switch(project, before))
        if work:
            _apply(project, work)
    _git(project, "config", _return_key(branch), before)
    left = _left_file(project, branch)
    left.parent.mkdir(parents=True, exist_ok=True)
    left.write_text("\0".join(others), encoding="utf-8", errors="surrogateescape")
    return replace(context, execution_root=project, environment="local")


def to_worktree(
    project: Path, context: ProjectContext, worktree: Path, make: Callable[[], ProjectContext], *, carry: bool,
) -> ProjectContext:
    """Take the session out of the project checkout, with what is not committed there if ``carry``.

    A session that came from a worktree goes back to it, and the checkout to the branch it was on.
    ``make`` creates a worktree for one that never had any.
    """
    branch = context.branch_name
    _require_settled(project)
    if not branch:
        return _to_new_worktree(project, make, carry=carry)
    if head_branch(project) != branch:
        # Somebody switched since. What lies there now is not this session's to take.
        if carry and _dirty(project):
            raise coded(
                WorktreeError(f"the project is no longer on {branch}, so its changes cannot go along"),
                "error.move_other_branch", branch=branch,
            )
        carry = False
    here = head_branch(project) == branch
    if here and not carry:
        _require_clean(project, new_files=False)
    if worktree.is_dir():
        _require_settled(worktree)
        _require_clean(worktree)
    left = _left_file(project, branch)
    work = _keep(project, branch, without=[*_OF_THE_PROJECT, *_read_left(left)]) if carry else ""
    with _undoing() as undo:
        if work:
            _clear(project, work)
            undo(lambda: _apply(project, work))
        if here:
            _switch(project, _way_back(project, context))
            undo(lambda: _git(project, "switch", branch))
        if worktree.is_dir():
            _git(worktree, "switch", branch)
            undo(lambda: _git(worktree, "switch", "--detach"))
        else:
            _git(project, "worktree", "prune")
            _git(project, "worktree", "add", str(worktree), branch)
            undo(lambda: _git(project, "worktree", "remove", "--force", str(worktree)))
        if work:
            _apply(worktree, work)
    _run(project, "config", "--unset-all", _return_key(branch))
    left.unlink(missing_ok=True)
    return replace(context, execution_root=worktree, environment="worktree")


def _to_new_worktree(project: Path, make: Callable[[], ProjectContext], *, carry: bool) -> ProjectContext:
    made = make()
    worktree, branch = made.execution_root, str(made.branch_name)

    def remove() -> None:
        _git(project, "worktree", "remove", "--force", str(worktree))
        _git(project, "branch", "-D", branch)

    with _undoing() as undo:
        undo(remove)
        if carry and (work := _keep(project, branch, without=[*_OF_THE_PROJECT])):
            _apply(worktree, work)
            _clear(project, work)
    return made


def _keep(root: Path, name: str, *, without: list[str] | None = None) -> str:
    """Everything that is not committed at ``root``, as a commit; "" when there is nothing.

    Files in ``without`` that Git does not track belong to somebody else and stay.
    """
    _require_settled(root)
    if not _dirty(root):
        return ""
    head = _git(root, "rev-parse", "HEAD")
    staged = _git(root, "write-tree")
    with tempfile.TemporaryDirectory(prefix="wright-index-") as folder:
        index = Path(folder) / "index"
        own = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-path", "index"))
        if own.is_file():
            shutil.copy2(own, index)
        environment = {"GIT_INDEX_FILE": str(index)}
        _git(root, "add", "--all", ":/", environment=environment)
        if others := set(without or ()) & set(_untracked(root)):
            _git(Path(_git(root, "rev-parse", "--show-toplevel")), "update-index", "--force-remove", "-z", "--stdin", environment=environment, given="\0".join(others))
        whole = _git(root, "write-tree", environment=environment)
    if whole == staged == _git(root, "rev-parse", "HEAD^{tree}"):
        return ""
    first = _git(root, "commit-tree", staged, "-p", head, "-m", "staged", environment=_IDENTITY)
    work = _git(root, "commit-tree", whole, "-p", head, "-p", first, "-m", "Work that moved with a session", environment=_IDENTITY)
    _git(root, "update-ref", f"refs/wright/moved/{name.rpartition('/')[2]}", work)
    return work


def _clear(root: Path, work: str) -> None:
    """Take the kept work out of a directory. Git refuses when a file has changed since it was kept."""
    try:
        _git(root, "read-tree", work)
        _run(root, "update-index", "-q", "--refresh")
        _git(root, "read-tree", "-m", "-u", work, "HEAD")
    except WorktreeError:
        _set_staged(root, work)
        raise


def _apply(root: Path, work: str) -> None:
    """Put the kept work into a clean directory. Git refuses to write over a file it does not know."""
    _git(root, "read-tree", "-m", "-u", "HEAD", work)
    _set_staged(root, work)


def _set_staged(root: Path, work: str) -> None:
    _git(root, "read-tree", f"{work}^2")
    _run(root, "update-index", "-q", "--refresh")


def _way_back(project: Path, context: ProjectContext) -> str:
    """What the checkout had before the session came to it."""
    kept = _run(project, "config", "--get", _return_key(str(context.branch_name))).stdout.strip()
    for name in (kept, context.base_branch or ""):
        if name and _run(project, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{name}^{{commit}}").returncode == 0:
            return name
    return _git(project, "rev-parse", "HEAD")


def _switch(root: Path, to: str) -> None:
    known = _run(root, "show-ref", "--verify", "--quiet", f"refs/heads/{to}").returncode == 0
    _git(root, "switch", *([] if known else ["--detach"]), to)


def _return_key(branch: str) -> str:
    # With the branch's other settings, so that it goes when the branch is deleted.
    return f"branch.{branch}.wrightreturn"


def _left_file(project: Path, branch: str) -> Path:
    """Names the untracked files the checkout had before the session came. They stay when it leaves."""
    return Path(_git(project, "rev-parse", "--path-format=absolute", "--git-path", f"wright/{branch.replace('/', '-')}.left"))


def _read_left(path: Path) -> list[str]:
    try:
        return [name for name in path.read_text(encoding="utf-8", errors="surrogateescape").split("\0") if name]
    except OSError:
        return []


def _untracked(root: Path) -> list[str]:
    top = Path(_git(root, "rev-parse", "--show-toplevel"))
    return [name for name in _git(top, "ls-files", "--others", "--exclude-standard", "-z").split("\0") if name]


def _dirty(root: Path, *, new_files: bool = True) -> int:
    """How many changes there are, with or without files Git does not know yet."""
    return len(_git(root, "status", "--porcelain", *([] if new_files else ["--untracked-files=no"])).splitlines())


def _require_clean(root: Path, *, new_files: bool = True) -> None:
    if count := _dirty(root, new_files=new_files):
        raise coded(
            WorktreeError(f"{root} has {count} uncommitted change(s); commit them or set them aside first"),
            "error.move_dirty", count=count, path=root,
        )


def _require_settled(root: Path) -> None:
    own = git_dir(root)
    if own is not None and any((own / name).exists() for name in _MIDWAY):
        raise coded(
            WorktreeError(f"a merge or rebase is not finished in {root}"), "error.move_midway", path=root,
        )


@contextmanager
def _undoing() -> Iterator[Callable[[Callable[[], object]], None]]:
    """Take back the steps so far, the last one first, when a later one fails."""
    steps: list[Callable[[], object]] = []
    try:
        yield steps.append
    except BaseException:
        for step in reversed(steps):
            try:
                step()
            except WorktreeError:
                logger.exception("a step of moving a session could not be taken back; its work is kept under refs/wright/moved")
                break
        raise


def _run(
    root: Path, *args: str, environment: Mapping[str, str] | None = None, given: str | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        git_command(root, *args), check=False, capture_output=True, text=True, encoding="utf-8", errors="surrogateescape", input=given,
        env={**os.environ, "LC_ALL": "C", **(environment or {})},
    )


def _git(root: Path, *args: str, environment: Mapping[str, str] | None = None, given: str | None = None) -> str:
    result = _run(root, *args, environment=environment, given=given)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip() or f"git {args[0]} failed"
        raise coded(WorktreeError(detail), "error.move_refused", reason=detail)
    return result.stdout.strip()


__all__ = ["to_checkout", "to_worktree"]
