"""Safe git worktree lifecycle for parallel Web sessions."""

from __future__ import annotations

import subprocess
from pathlib import Path

from ...common.errors import coded
from ...core.git import git_command, head_branch
from ...core.paths import project_id, wright_home
from ...domain.model.workspace.project import ProjectContext
from ...domain.model.workspace.worktree import ArchiveResult, WorktreeError
from .handoff import to_checkout, to_worktree
from .worktree_files import copy_included

MAX_BRANCHES = 200


def _git(root: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(
        git_command(root, *args),
        check=False,
        capture_output=True,
        text=True,
    )
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise WorktreeError(detail or f"git {' '.join(args)} failed")
    return result.stdout.strip()


class WorktreeManager:
    def __init__(self, project_root: Path) -> None:
        self.project_root = project_root.expanduser().resolve()

    @property
    def is_git(self) -> bool:
        return bool(_git(self.project_root, "rev-parse", "--is-inside-work-tree", check=False))

    @property
    def current_head(self) -> str:
        if not self.is_git:
            raise WorktreeError("workspace is not a git repository")
        return _git(self.project_root, "rev-parse", "HEAD")

    def branches(self) -> list[dict[str, object]]:
        """Branches a worktree can start from, the most recently used first and the current one before them."""
        if not self.is_git:
            return []
        current = head_branch(self.project_root)
        listed = _git(
            self.project_root, "for-each-ref", "--sort=-committerdate", f"--count={MAX_BRANCHES}",
            "--format=%(refname)%09%(symref)", "refs/heads", "refs/remotes", check=False,
        )
        found: list[dict[str, object]] = []
        for line in listed.splitlines():
            ref, _, points_to = line.partition("\t")
            if points_to:  # origin/HEAD, which names another branch of the list
                continue
            remote = ref.startswith("refs/remotes/")
            name = ref.removeprefix("refs/remotes/" if remote else "refs/heads/")
            found.append({"name": name, "remote": remote, "current": not remote and name == current})
        return sorted(found, key=lambda item: not item["current"])

    def _start(self, branch: str) -> str:
        for namespace in ("refs/heads", "refs/remotes"):
            commit = _git(
                self.project_root, "rev-parse", "--verify", "--quiet", "--end-of-options",
                f"{namespace}/{branch}^{{commit}}", check=False,
            )
            if commit:
                return commit
        raise coded(WorktreeError(f"no branch named {branch}"), "error.no_such_branch", branch=branch)

    def create(self, session_id: str, branch: str = "") -> ProjectContext:
        """A checkout of its own for one session, from ``branch`` or what is checked out, with the files it needs."""
        if not self.is_git:
            return ProjectContext.local(self.project_root)
        base_commit = self._start(branch) if branch else self.current_head
        branch_name = f"wright/{session_id}"
        destination = self.path_of(session_id)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            raise WorktreeError(f"worktree path already exists: {destination}")
        _git(
            self.project_root,
            "worktree",
            "add",
            "-b",
            branch_name,
            str(destination),
            base_commit,
        )
        copy_included(self.project_root, destination)
        return ProjectContext(
            project_root=self.project_root,
            execution_root=destination,
            environment="worktree",
            base_commit=base_commit,
            branch_name=branch_name,
            base_branch=branch or head_branch(self.project_root),
        )

    def path_of(self, session_id: str) -> Path:
        """Where the worktree of a session is, or would be."""
        return (wright_home() / "worktrees" / project_id(self.project_root) / session_id).resolve()

    def move(self, session_id: str, context: ProjectContext, environment: str, *, carry: bool = True) -> ProjectContext:
        """Take a session with its branch and uncommitted work to the project checkout, or to a worktree of its own."""
        if not self.is_git:
            raise WorktreeError("workspace is not a git repository")
        if environment == "worktree":
            return to_worktree(
                self.project_root, context, self.path_of(session_id), lambda: self.create(session_id), carry=carry,
            )
        self.validate(context)
        return to_checkout(self.project_root, context)

    def remove_left_behind(self, session_id: str) -> None:
        """Remove the worktree a session moved out of, unless somebody worked there since."""
        path = self.path_of(session_id)
        if path.is_dir() and head_branch(path) is None and not _git(path, "status", "--porcelain", check=False):
            _git(self.project_root, "worktree", "remove", str(path), check=False)

    def validate(self, context: ProjectContext) -> None:
        """Reject a worktree context that Wright did not create for this project."""
        expected_root = (
            wright_home() / "worktrees" / project_id(self.project_root)
        ).resolve()
        try:
            context.execution_root.resolve().relative_to(expected_root)
        except ValueError as exc:
            raise WorktreeError("worktree path is outside Wright's managed root") from exc
        if not context.branch_name or not context.branch_name.startswith("wright/"):
            raise WorktreeError("worktree branch is not managed by Wright")

    def inspect(self, context: ProjectContext) -> dict[str, object]:
        if context.environment != "worktree":
            return {
                "dirty": bool(
                    self.is_git
                    and _git(context.execution_root, "status", "--porcelain", check=False)
                ),
                "new_commits": 0,
            }
        self.validate(context)
        dirty = bool(_git(context.execution_root, "status", "--porcelain"))
        new_commits = int(
            _git(
                context.execution_root,
                "rev-list",
                "--count",
                f"{context.base_commit}..HEAD",
            )
        )
        return {"dirty": dirty, "new_commits": new_commits}

    def archive(self, context: ProjectContext, merged: str = "") -> ArchiveResult:
        """Remove the worktree with its branch when nothing is lost: its work is ``merged``, or there is none."""
        if context.environment != "worktree":
            return ArchiveResult(
                removed=False,
                retained=True,
                reason="local checkout is retained",
                path=context.execution_root,
            )
        self.validate(context)
        state = self.inspect(context)
        if merged and _git(context.execution_root, "rev-parse", "HEAD") == merged:
            state["new_commits"] = 0
        if state["dirty"] or state["new_commits"]:
            details = []
            if state["dirty"]:
                details.append("uncommitted or untracked changes")
            if state["new_commits"]:
                details.append(f"{state['new_commits']} new commit(s)")
            return ArchiveResult(
                removed=False,
                retained=True,
                reason="; ".join(details),
                path=context.execution_root,
                branch_name=context.branch_name,
            )
        _git(self.project_root, "worktree", "remove", str(context.execution_root))
        if context.branch_name:
            _git(self.project_root, "branch", "-D", context.branch_name)
        return ArchiveResult(
            removed=True,
            retained=False,
            reason="merged worktree removed" if merged else "clean worktree with no new commits removed",
            path=context.execution_root,
            branch_name=context.branch_name,
        )
