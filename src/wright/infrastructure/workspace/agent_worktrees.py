"""A worktree for one subagent, and the three-way merge that brings its work back.

It starts from what the directory of the main conversation holds at that
moment, so work nobody committed yet is there too, as a commit that only the
subagent's branch has. The merge compares three states of each file the
subagent changed: that start, the subagent's file, and the file as it is in the
main directory by then. Nothing is staged or committed there.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from ...core.git import git_command, head_branch
from ...core.paths import project_id, wright_home
from ...domain.gateway.agent_worktrees import MergeConflict, MergeOutcome
from ...domain.model.workspace.project import ProjectContext
from ...domain.model.workspace.worktree import WorktreeError
from .worktree_files import copy_included

_IDENTITY = {
    f"GIT_{role}_{field}": value
    for role in ("AUTHOR", "COMMITTER") for field, value in (("NAME", "Wright"), ("EMAIL", "wright@localhost"))
}
_TEXT_MODES = frozenset({"100644", "100755"})
_HERE, _THERE = "main conversation", "subagent"
_CREATING = threading.Lock()


@dataclass(frozen=True)
class _File:
    mode: str
    blob: str


class GitAgentWorktrees:
    def __init__(self, project_root: Path, setup: Callable[[], tuple[str, str]]) -> None:
        self._project = project_root.expanduser().resolve()
        self._setup = setup

    def setup_command(self) -> tuple[str, str]:
        return self._setup()

    def create(self, root: Path, name: str) -> ProjectContext:
        top = self._top(root)
        parent = wright_home() / "worktrees" / project_id(self._project)
        parent.mkdir(parents=True, exist_ok=True)
        # Only now: resolved while another subagent makes the folder, Windows returns a path that Git refuses.
        destination = parent.resolve() / name
        if destination.exists():
            raise WorktreeError(f"worktree path already exists: {destination}")
        branch = f"wright/{name}"
        base = _commit_of_everything(top, "What the main conversation had when this subagent started")
        with _CREATING:
            _git(top, "worktree", "prune")
            _git(top, "worktree", "add", "-q", "-B", branch, str(destination), base)
        folder = destination / root.resolve().relative_to(top)
        # A folder with nothing in it that Git keeps.
        folder.mkdir(parents=True, exist_ok=True)
        copy_included(self._project, folder)
        return ProjectContext(
            project_root=self._project, execution_root=folder, environment="worktree",
            base_commit=base, branch_name=branch, base_branch=head_branch(top),
        )

    def changed_files(self, context: ProjectContext) -> list[str]:
        top = self._own_top(context)
        return sorted(_changes(top, str(context.base_commit), _tree_of_everything(top)))

    def merge(self, context: ProjectContext, into: Path, *, mark_conflicts: bool) -> MergeOutcome:
        source, target = self._own_top(context), self._top(into)
        # The objects of both are in one repository, so either can read the other's.
        changes = _changes(source, str(context.base_commit), _tree_of_everything(source))
        if not changes:
            return MergeOutcome()
        now = _entries(target, _tree_of_everything(target), list(changes))
        results: dict[str, _File | None] = {}
        conflicts: list[MergeConflict] = []
        for path, (base, theirs) in changes.items():
            ours = now.get(path)
            if ours == theirs:
                continue
            if ours == base:
                results[path] = theirs
                continue
            merged, conflict = _merge_file(target, path, base, ours, theirs)
            if conflict is not None:
                conflicts.append(conflict)
            if merged is not None:
                results[path] = merged
        if conflicts and not mark_conflicts:
            return MergeOutcome(conflicts=tuple(conflicts), applied=False)
        _write(target, results, now)
        return MergeOutcome(merged=tuple(sorted(results)), conflicts=tuple(conflicts))

    def remove(self, context: ProjectContext, *, keep_work: bool = False) -> None:
        branch = str(context.branch_name)
        if not context.execution_root.is_dir():
            _run(self._project, "worktree", "prune")
            if not keep_work:
                _run(self._project, "branch", "-D", branch)
            return
        top = self._own_top(context)
        if keep_work:
            work = _commit_of_everything(top, "Work of a subagent")
            _git(top, "update-ref", f"refs/heads/{branch}", work)
        _git(self._project, "worktree", "remove", "--force", str(top))
        if not keep_work:
            _run(self._project, "branch", "-D", branch)

    def _own_top(self, context: ProjectContext) -> Path:
        """The root of the worktree, refusing any directory that is not one of a subagent."""
        managed = (wright_home() / "worktrees" / project_id(self._project)).resolve()
        if not context.execution_root.resolve().is_relative_to(managed):
            raise WorktreeError("worktree path is outside Wright's managed root")
        if not str(context.branch_name or "").startswith("wright/") or not context.base_commit:
            raise WorktreeError("worktree branch is not managed by Wright")
        return self._top(context.execution_root)

    @staticmethod
    def _top(root: Path) -> Path:
        found = _run(root, "rev-parse", "--show-toplevel")
        if found.returncode != 0:
            raise WorktreeError("a directory of its own needs a Git repository")
        if _run(root, "rev-parse", "--verify", "--quiet", "HEAD").returncode != 0:
            raise WorktreeError("a directory of its own needs a repository with at least one commit")
        return Path(_text(found.stdout)).resolve()


def _tree_of_everything(top: Path) -> str:
    """The files of a directory as a Git tree, with new ones and without ignored ones. Its index stays as it is."""
    with _index_like(top) as environment:
        _git(top, "add", "--all", ".", environment=environment)
        return _git(top, "write-tree", environment=environment)


def _commit_of_everything(top: Path, message: str) -> str:
    head = _git(top, "rev-parse", "HEAD")
    tree = _tree_of_everything(top)
    if tree == _git(top, "rev-parse", "HEAD^{tree}"):
        return head
    return _git(top, "commit-tree", tree, "-p", head, "-m", message, environment=_IDENTITY)


@contextmanager
def _index_like(top: Path) -> Iterator[dict[str, str]]:
    own = Path(_git(top, "rev-parse", "--path-format=absolute", "--git-path", "index"))
    with tempfile.TemporaryDirectory(prefix="wright-index-") as folder:
        index = Path(folder) / "index"
        if own.is_file():
            # With its time: Git reads again what changed since, and would take a change of that moment for none.
            shutil.copy2(own, index)
        yield {"GIT_INDEX_FILE": str(index)}


def _changes(top: Path, base: str, tree: str) -> dict[str, tuple[_File | None, _File | None]]:
    """Each file that differs between two trees, as it was and as it is; None where it is not there."""
    raw = _run(top, "diff-tree", "-r", "-z", "--raw", "--no-renames", "--no-abbrev", f"{base}^{{tree}}", tree)
    if raw.returncode != 0:
        raise WorktreeError(_text(raw.stderr) or "git diff-tree failed")
    fields = raw.stdout.split(b"\0")
    found = {}
    for header, name in zip(fields[::2], fields[1::2], strict=False):
        old_mode, new_mode, old, new, _ = _text(header).lstrip(":").split(" ", 4)
        found[os.fsdecode(name)] = (
            _File(old_mode, old) if old_mode != "000000" else None, _File(new_mode, new) if new_mode != "000000" else None,
        )
    return found


def _entries(top: Path, tree: str, paths: Sequence[str]) -> dict[str, _File]:
    wanted = set(paths)
    listed = _run(top, "ls-tree", "-r", "-z", tree)
    if listed.returncode != 0:
        raise WorktreeError(_text(listed.stderr) or "git ls-tree failed")
    found = {}
    for line in filter(None, listed.stdout.split(b"\0")):
        details, _, name = line.partition(b"\t")
        path = os.fsdecode(name)
        if path in wanted:
            mode, _, blob = _text(details).split(" ")
            found[path] = _File(mode, blob)
    return found


def _merge_file(
    top: Path, path: str, base: _File | None, ours: _File | None, theirs: _File | None,
) -> tuple[_File | None, MergeConflict | None]:
    """One file that changed on both sides: what to write, if anything, and what is in conflict."""
    if ours is None:
        return None, MergeConflict(path, "deleted_here")
    if theirs is None:
        return None, MergeConflict(path, "deleted_there")
    if {ours.mode, theirs.mode} - _TEXT_MODES or (base is not None and base.mode not in _TEXT_MODES):
        return None, MergeConflict(path, "both_changed")
    mode = theirs.mode if base is not None and theirs.mode != base.mode else ours.mode
    with tempfile.TemporaryDirectory(prefix="wright-merge-") as folder:
        names = []
        for label, side in (("ours", ours), ("base", base), ("theirs", theirs)):
            content = _run(top, "cat-file", "blob", side.blob).stdout if side is not None else b""
            (Path(folder) / label).write_bytes(content)
            names.append(str(Path(folder) / label))
        merged = _run(top, "merge-file", "-p", "-L", _HERE, "-L", "before", "-L", _THERE, *names)
        # The number of conflicts, and 255 for a file that is not text.
        if merged.returncode < 0 or merged.returncode > 127:
            return None, MergeConflict(path, "both_changed")
        result = Path(folder) / "merged"
        result.write_bytes(merged.stdout)
        blob = _git(top, "hash-object", "-w", "--no-filters", str(result))
    conflict = MergeConflict(path, "both_changed", marked=True) if merged.returncode else None
    return _File(mode, blob), conflict


def _write(top: Path, results: Mapping[str, _File | None], expected: Mapping[str, _File]) -> None:
    """Write the merged files the way a checkout would, unless somebody changed one of them meanwhile."""
    if not results:
        return
    if _entries(top, _tree_of_everything(top), list(results)) != {p: f for p, f in expected.items() if p in results}:
        raise WorktreeError("files changed during the merge; nothing was merged, try again")
    for path in results:
        # A link on the way could lead out of the directory.
        if not (top / path).parent.resolve().is_relative_to(top):
            raise WorktreeError(f"{path} is reached through a link; nothing was merged")
        if expected.get(path) is None and os.path.lexists(top / path):
            raise WorktreeError(f"{path} is ignored by Git here and would be overwritten; nothing was merged")
    written = {path: file for path, file in results.items() if file is not None}
    with tempfile.TemporaryDirectory(prefix="wright-index-") as folder:
        environment = {"GIT_INDEX_FILE": str(Path(folder) / "index")}
        listing = b"".join(f"{file.mode} {file.blob}\t".encode() + os.fsencode(path) + b"\0" for path, file in written.items())
        _git(top, "update-index", "-z", "--index-info", environment=environment, given=listing)
        _git(top, "checkout-index", "--all", "--force", environment=environment)
    for path in results.keys() - written.keys():
        target = top / path
        target.unlink(missing_ok=True)
        for folder_path in target.parents:
            if folder_path == top or any(folder_path.iterdir()):
                break
            folder_path.rmdir()


def _run(
    root: Path, *args: str, environment: Mapping[str, str] | None = None, given: bytes | None = None,
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        git_command(root, *args), check=False, capture_output=True, input=given,
        env={**os.environ, "LC_ALL": "C", **(environment or {})},
    )


def _git(root: Path, *args: str, environment: Mapping[str, str] | None = None, given: bytes | None = None) -> str:
    result = _run(root, *args, environment=environment, given=given)
    if result.returncode != 0:
        raise WorktreeError(_text(result.stderr or result.stdout) or f"git {args[0]} failed")
    return _text(result.stdout)


def _text(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace").strip()


__all__ = ["GitAgentWorktrees"]
