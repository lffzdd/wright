"""The user's own way from a branch to where it belongs: push, pull request, merge, clean up."""

import json
from types import SimpleNamespace

import pytest

from tests.runtime_helpers import posix_only
from wright.application.workspace import branch
from wright.application.workspace.changes import DiffError
from wright.common.errors import error_display
from wright.domain.model.llm.events import ContentDone
from wright.domain.model.workspace.project import ProjectContext
from wright.infrastructure.publishing import GitHubPullRequests
from wright.infrastructure.workspace.worktrees import WorktreeManager

pytestmark = posix_only

LINK = "https://example.test/team/app/pull/7"


@pytest.fixture
def team(lab):
    """The remote has an owner, as on GitHub, and the checkout is on main again."""
    (lab.remotes / "team").mkdir()
    (lab.remotes / "app.git").rename(lab.remotes / "team" / "app.git")
    lab.git("remote", "set-url", "origin", "git@example.test:team/app.git")
    lab.git("switch", "-q", "main")
    lab.forget()
    return lab


@pytest.fixture
def tree(team):
    """A session in a worktree of its own, with one commit."""
    context = WorktreeManager(team.work).create("one")
    team.commit("add notes", cwd=context.execution_root)
    return context


def serve(lab, context, *, execution="idle", llm=None):
    state = SimpleNamespace(workspace_dir=context.execution_root, display_title=lambda: "Add notes")
    runtime = SimpleNamespace(
        project_context=context, session_state=state, permissions=SimpleNamespace(publisher=lab.publisher),
        pull_requests=GitHubPullRequests(), text_llm=llm,
    )
    return SimpleNamespace(runtime=runtime, session_id="one", summary=lambda: {"execution": execution})


def refused(action, *args, **kwargs):
    with pytest.raises(DiffError) as caught:
        action(*args, **kwargs)
    return error_display(caught.value)[0]


def pull(commit, **fields):
    """What GitHub's GraphQL answers for one pull request."""
    node = {"number": 7, "title": "Add notes", "url": LINK, "state": "OPEN", "baseRefName": "main", "headRefOid": commit,
            "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN", **fields}
    return {"POST graphql": {"out": {"data": {"repository": {"viewerDefaultMergeMethod": "SQUASH", "pullRequests": {"nodes": [node]}}}}}}


def head(context, lab):
    return lab.git("rev-parse", "HEAD", cwd=context.execution_root)


def test_the_state_tells_what_is_left_to_do(team, tree):
    service = serve(team, tree)
    (tree.execution_root / "draft.txt").write_text("draft")
    state = branch.branch_state(service)
    assert (state["branch"], state["base"], state["commits"], state["unpushed"]) == ("wright/one", "main", 1, 1)
    assert (state["uncommitted"], state["pushed"], state["merged"], state["can_merge"]) == (1, False, False, True)
    assert state["subjects"] == ["add notes"]
    # Looking contacts nobody.
    assert not team.contacted
    assert branch.branch_state(serve(team, ProjectContext.local(team.root / "home"))) == {"branch": ""}


def test_pushing_records_what_the_remote_has(team, tree):
    service = serve(team, tree)
    state = branch.push_branch(service)
    assert team.heads("team/app")["refs/heads/wright/one"] == head(tree, team)
    assert state["pushed"] and state["unpushed"] == 0
    assert team.git("rev-parse", "--abbrev-ref", "wright/one@{upstream}") == "origin/wright/one"
    # What is not committed goes only with a message for it.
    (tree.execution_root / "draft.txt").write_text("draft")
    assert branch.push_branch(service)["uncommitted"] == 1
    state = branch.push_branch(service, "add a draft")
    assert (state["uncommitted"], state["subjects"][0]) == (0, "add a draft")


def test_a_busy_session_pushes_nothing(team, tree):
    with pytest.raises(ValueError, match="wait until the session is idle"):
        branch.push_branch(serve(team, tree, execution="running"))
    assert not team.contacted


def test_commits_of_others_are_not_overwritten(team, tree):
    service = serve(team, tree)
    branch.push_branch(service)
    other = team.root / "other"
    team.git("clone", "-q", "-b", "wright/one", "git@example.test:team/app.git", str(other), cwd=team.root)
    theirs = team.commit("theirs", cwd=other)
    team.git("push", "-q", cwd=other)
    team.commit("mine", cwd=tree.execution_root)
    assert refused(branch.push_branch, service) == "error.push_behind"
    assert team.heads("team/app")["refs/heads/wright/one"] == theirs


def test_a_pull_request_takes_everything_along(team, tree):
    (tree.execution_root / "draft.txt").write_text("draft")
    team.gh_answers({"out": {"html_url": LINK, "number": 7}})
    opened = branch.open_pull_request(serve(team, tree), "Add notes", "Why.", draft=True, include_uncommitted=True)
    assert opened["url"] == LINK
    assert team.git("status", "--porcelain", cwd=tree.execution_root) == ""
    assert team.heads("team/app")["refs/heads/wright/one"] == head(tree, team)
    assert json.loads(team.gh_calls()[-1]["body"]) == {
        "title": "Add notes", "body": "Why.", "head": "team:wright/one", "base": "main", "draft": True}


def test_without_gh_the_branch_is_still_pushed(team, tree):
    team.gh_answers({"out": {}, "code": 4, "err": "To get started with GitHub CLI, please run:  gh auth login"})
    assert refused(branch.open_pull_request, serve(team, tree), "Add notes") == "error.gh_signed_out"
    assert "refs/heads/wright/one" in team.heads("team/app")


def test_the_main_branch_has_no_pull_request(team):
    service = serve(team, ProjectContext.local(team.work))
    assert branch.branch_state(service)["base"] == ""
    assert refused(branch.open_pull_request, service, "Add notes") == "error.pr_needs_branch"


def test_checks_and_comments_come_with_the_pull_request(team, tree):
    def run(number, name, conclusion, **more):
        return {"__typename": "CheckRun", "databaseId": number, "name": name, "status": "COMPLETED", "conclusion": conclusion,
                "detailsUrl": f"https://example.test/{number}", "checkSuite": {"app": {"slug": "github-actions"}}, **more}

    def said(who, text, **more):
        return {"author": {"login": who}, "body": text, "url": LINK, **more}

    checks = [run(1, "test", "FAILURE"), run(2, "lint", "SUCCESS"), run(3, "test", "FAILURE"), run(4, "docs", None, status="QUEUED"),
              {"__typename": "StatusContext", "context": "deploy", "state": "ERROR", "targetUrl": "javascript:alert(1)", "description": "no"}]
    answer = pull(
        head(tree, team), mergeStateStatus="BLOCKED",
        commits={"nodes": [{"commit": {"statusCheckRollup": {"contexts": {"nodes": checks}}}}]},
        reviewThreads={"nodes": [
            {"id": "T1", "isResolved": False, "path": "a.py", "line": 3, "comments": {"nodes": [said("ann", "<!-- id -->\n<sub>why?</sub>"), said("bo", "yes, why?")]}},
            {"isResolved": True, "path": "b.py", "line": 1, "comments": {"nodes": [said("ann", "done")]}}]},
        reviews={"nodes": [{**said("ann", "Here are some suggestions"), "author": {"__typename": "Bot", "login": "ann"}}]},
        comments={"nodes": [said("me", "mine", viewerDidAuthor=True), said("ann", "nice"),
                            # A bot that reports what it is doing has said nothing to answer.
                            said("bot", "<!-- state: {} -->\n<details>\n<summary><b>Review</b>: running</summary>\n"
                                        "<details>more</details>\n| a | b |\n</details>")]},
    )
    log = "2026-01-01T00:00:00.0Z \x1b[31mE assert 1 == 2\x1b[0m\n2026-01-01T00:00:00.0Z ##[error]exit code 1\n2026-01-01T00:00:00.0Z cleaning up\n"
    team.gh_answers({"out": {}}, **answer, **{"GET repos/team/app/actions/jobs/3/logs": {"text": log}})
    service = serve(team, tree)

    found = branch.pull_request(service)["pull_request"]
    assert [(check["name"], check["state"], check["job"]) for check in found["checks"]] == [
        ("lint", "passed", 2), ("test", "failed", 3), ("docs", "running", 4), ("deploy", "failed", 0)]
    assert found["checks"][-1]["url"] == "" and found["merge"] == "blocked" and found["state"] == "open"
    assert [(item["path"], item["line"], item["author"]) for item in found["remarks"]] == [("a.py", 3, "ann"), ("", None, "ann")]

    failed = branch.pull_request_problems(service, "checks")
    assert "E assert 1 == 2\n##[error]exit code 1" in failed["text"] and "cleaning up" not in failed["text"]
    assert "## deploy" in failed["text"] and "lint" not in failed["text"]
    comments = branch.pull_request_problems(service, "comments")["text"]
    assert "ann: why?" in comments and "## a.py:3 (ann)" in comments and "bo: yes, why?" in comments and "done" not in comments


def test_a_comment_can_be_marked_as_resolved(team, tree):
    said = {"author": {"login": "ann"}, "body": "why?", "url": LINK}
    team.gh_answers({"out": {}}, **pull(head(tree, team), reviewThreads={"nodes": [
        {"id": "T1", "isResolved": False, "path": "a.py", "line": 3, "comments": {"nodes": [said]}}]}))
    service = serve(team, tree)
    assert refused(branch.resolve_remark, service, "T2") == "error.pr_gone"
    assert branch.resolve_remark(service, "T1") == {"resolved": True}
    body = json.loads(team.gh_calls()[-1]["body"])
    assert "resolveReviewThread" in body["query"] and body["variables"] == {"thread": "T1"}


def test_an_older_finished_pull_request_is_not_this_one(team, tree):
    team.gh_answers({"out": {}}, **pull("0" * 40, state="MERGED"))
    assert branch.pull_request(serve(team, tree)) == {"pull_request": None}


def test_merging_on_github_and_cleaning_up(team, tree):
    service = serve(team, tree)
    branch.push_branch(service)
    commit = head(tree, team)
    team.gh_answers({"out": {}}, **pull(commit), PUT={"out": {"merged": True}})
    assert refused(branch.merge_pull_request, service, "0" * 40) == "error.pr_moved"
    assert branch.merged_commit(service) == ""
    assert branch.merge_pull_request(service, commit) == {"merged": True}
    call = team.gh_calls()[-1]
    assert "repos/team/app/pulls/7/merge" in call["argv"]
    assert json.loads(call["body"]) == {"sha": commit, "merge_method": "squash"}

    # GitHub squashed it: main has the work in a commit of its own.
    other = team.root / "other"
    team.git("clone", "-q", "git@example.test:team/app.git", str(other), cwd=team.root)
    squashed = team.commit("Add notes (#7)", cwd=other)
    team.git("push", "-q", cwd=other)
    team.gh_answers({"out": {}}, **pull(commit, state="MERGED"))
    assert branch.merged_commit(service) == commit
    branch.update_base(service)
    assert team.git("rev-parse", "main") == squashed and team.git("status", "--porcelain") == ""

    worktrees = WorktreeManager(team.work)
    assert worktrees.archive(tree).retained
    assert worktrees.archive(tree, "0" * 40).retained
    assert worktrees.archive(tree, commit).removed
    assert not tree.execution_root.exists() and "wright/one" not in team.git("branch")


def test_a_local_merge_reaches_the_checkout(team, tree):
    service = serve(team, tree)
    (tree.execution_root / "draft.txt").write_text("draft")
    (team.work / "mine.txt").write_text("not tracked")
    assert branch.merge_locally(service, "add a draft") == {"merged": True, "conflicts": []}
    assert (team.work / "draft.txt").is_file() and (team.work / "mine.txt").is_file()
    assert branch.branch_state(service)["merged"] and branch.merged_commit(service) == head(tree, team)
    assert not team.contacted


def test_a_local_merge_leaves_the_users_changes_alone(team, tree):
    [tracked] = team.git("ls-files").splitlines()
    (team.work / tracked).write_text("mine")
    before = team.git("rev-parse", "main")
    assert refused(branch.merge_locally, serve(team, tree)) == "error.merge_dirty"
    assert (team.work / tracked).read_text() == "mine" and team.git("rev-parse", "main") == before


@pytest.mark.parametrize("checked_out", [True, False])
def test_a_conflict_names_the_files_and_changes_nothing(team, tree, checked_out):
    (tree.execution_root / "same.txt").write_text("theirs")
    (team.work / "same.txt").write_text("ours")
    team.git("add", "."), team.git("commit", "-qm", "ours")
    before = team.git("rev-parse", "main")
    if not checked_out:
        team.git("switch", "-qc", "elsewhere")
    assert branch.merge_locally(serve(team, tree), "theirs") == {"merged": False, "conflicts": ["same.txt"]}
    assert team.git("rev-parse", "main") == before and team.git("status", "--porcelain") == ""


def test_a_base_that_is_not_checked_out_is_merged_too(team, tree):
    team.commit("meanwhile")
    team.git("switch", "-qc", "elsewhere")
    assert branch.merge_locally(serve(team, tree))["merged"]
    assert team.git("log", "-1", "--format=%s", "main") == "Merge branch 'wright/one' into main"
    assert len(team.git("ls-tree", "--name-only", "main").splitlines()) == 3
    assert team.git("branch", "--show-current") == "elsewhere" and team.git("status", "--porcelain") == ""


def test_the_name_for_a_pull_request_is_one_short_line(team, tree):
    service = serve(team, tree)
    assert branch.branch_state(service)["title"] == "Add notes"
    service.runtime.session_state.display_title = lambda: "word " * 40 + "\nand more"
    title = branch.branch_state(service)["title"]
    assert len(title) <= 70 and title.endswith("word…")


def test_the_small_model_writes_a_commit_message(team, tree):
    asked = []

    def llm(messages, *_args, **_kwargs):
        asked.append(messages[-1]["content"])
        yield ContentDone(content='{"title": "add a draft", "body": ""}')

    (tree.execution_root / "draft.txt").write_text("draft")
    assert branch.describe_commit(serve(team, tree, llm=llm)) == {"message": "add a draft"}
    assert "draft.txt" in asked[0] and "add notes" in asked[0]
    assert refused(branch.describe_commit, serve(team, tree)) == "error.pr_no_text"


def test_the_small_model_writes_the_text(team, tree):
    asked = []

    def llm(messages, *_args, **_kwargs):
        asked.append(messages[-1]["content"])
        yield ContentDone(content='```json\n{"title": "Add notes", "body": "- Notes"}\n```')

    (tree.execution_root / ".github").mkdir()
    (tree.execution_root / ".github" / "pull_request_template.md").write_text("## Why")
    assert branch.describe_pull_request(serve(team, tree, llm=llm)) == {"title": "Add notes", "body": "- Notes"}
    assert "add notes" in asked[0] and "## Why" in asked[0]
    assert refused(branch.describe_pull_request, serve(team, tree)) == "error.pr_no_text"
