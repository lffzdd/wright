import subprocess

from wright.core.git import branch_at, head_branch


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def test_reads_the_checked_out_branch_from_any_folder_in_the_checkout(tmp_path):
    _git(tmp_path, "init", "-q", "-b", "feat/orders")
    (tmp_path / "src").mkdir()
    assert head_branch(tmp_path) == "feat/orders"
    assert head_branch(tmp_path / "src") == "feat/orders"


def test_follows_a_linked_worktree_and_reports_none_when_detached_or_outside(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x")
    _git(repo, "worktree", "add", "-q", "-b", "wright/s1", str(tmp_path / "wt"))
    assert head_branch(tmp_path / "wt") == "wright/s1"

    _git(repo, "checkout", "-q", "--detach")
    assert head_branch(repo) is None
    assert head_branch(tmp_path / "elsewhere") is None


def _reflog(repo, *switches):
    """Writes a HEAD reflog with one branch switch per ``(time, from, to)``."""
    zero = "0" * 40
    lines = [f"{zero} {zero} T <t@t> {at} +0000\tcheckout: moving from {old} to {new}\n" for at, old, new in switches]
    lines.insert(1, f"{zero} {zero} T <t@t> 150 +0000\tcommit: unrelated\n")
    (repo / ".git" / "logs").mkdir(parents=True, exist_ok=True)
    (repo / ".git" / "logs" / "HEAD").write_text("".join(lines))


def test_branch_at_reads_which_branch_was_checked_out_at_a_time(tmp_path):
    _git(tmp_path, "init", "-q", "-b", "main")
    _reflog(tmp_path, (100, "main", "feat/a"), (200, "feat/a", "fix/b"), (300, "fix/b", "a" * 40))

    assert branch_at(tmp_path, 50) == "main"  # before the first switch: where it switched from
    assert branch_at(tmp_path, 100) == "feat/a"
    assert branch_at(tmp_path, 250) == "fix/b"
    assert branch_at(tmp_path, 400) is None  # a detached commit
    # A changed log is read again.
    _reflog(tmp_path, (100, "main", "feat/a"), (350, "a" * 40, "release"))
    assert branch_at(tmp_path, 400) == "release"


def test_branch_at_without_switches_is_the_current_branch(tmp_path):
    _git(tmp_path, "init", "-q", "-b", "trunk")
    assert branch_at(tmp_path, 1.0) == "trunk"
    assert branch_at(tmp_path / "missing", 1.0) == "trunk"
    assert branch_at(tmp_path.parent / "not-a-repo-xyz", 1.0) is None
