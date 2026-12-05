import subprocess

from wright.core.git import head_branch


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
