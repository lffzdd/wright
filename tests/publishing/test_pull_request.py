"""``create_pull_request`` against a fake ``gh``."""

import json
import shutil

import pytest

from tests.runtime_helpers import posix_only
from wright.domain.policy.permission.types import PermissionResponse

pytestmark = posix_only

LINK = "https://example.test/team/app/pull/7"
TEXT = {"title": "Add the feature", "body": "Why and how.\n\n- tested", "base": "main"}


@pytest.fixture
def pushed(lab):
    """The branch is on the remote, whose address has an owner."""
    (lab.remotes / "team").mkdir()
    (lab.remotes / "app.git").rename(lab.remotes / "team" / "app.git")
    lab.git("remote", "set-url", "origin", "git@example.test:team/app.git")
    lab.git("push", "-q", "origin", "feature")
    lab.gh_answers({"out": {"html_url": LINK, "number": 7, "head": {"sha": lab.git("rev-parse", "HEAD")}}})
    lab.forget()
    return lab


def test_the_approval_shows_the_whole_request_and_the_link_comes_back(pushed):
    caller = pushed.session("allow_once")
    result = caller.call("create_pull_request", **TEXT, draft=True)
    assert result.ok, result.err
    assert result.data["url"] == LINK and result.data["number"] == 7

    shown = caller.prompts[0].publication
    assert {key: shown[key] for key in TEXT} == TEXT and shown["draft"]
    assert (shown["repository"], shown["head"]) == ("example.test/team/app", "team:feature")
    assert [item["subject"] for item in shown["commits"]] == ["add the feature"]
    assert [choice.id for choice in caller.prompts[0].choices] == [
        "allow_once", "allow_session_publication", "allow_project_publication", "deny"]

    [call] = pushed.gh_calls()
    assert json.loads(call["body"]) == {**TEXT, "head": "team:feature", "draft": True}
    assert call["argv"][:5] == ["api", "--hostname", "example.test", "--method", "POST"]
    assert "repos/team/app/pulls" in call["argv"]
    assert str(pushed.work) not in call["cwd"]


def test_a_long_text_is_shown_in_full(pushed):
    body = "line\n" * 2000
    caller = pushed.session("deny")
    caller.call("create_pull_request", **{**TEXT, "body": body})
    assert body in caller.prompts[0].preview and not caller.prompts[0].preview_truncated


@pytest.mark.parametrize("answer", ["deny", None])
def test_refusal_opens_nothing(pushed, answer):
    assert not pushed.session(answer).call("create_pull_request", **TEXT).ok
    assert not pushed.contacted


def test_a_repository_can_be_remembered(pushed):
    caller = pushed.session("allow_project_publication")
    assert caller.call("create_pull_request", **TEXT).ok
    later = pushed.session("deny")
    assert later.call("create_pull_request", **{**TEXT, "title": "Another"}).ok
    assert not later.prompts
    pushed.commit("one more")
    assert not later.call("git_push").ok and len(later.prompts) == 1


def test_bypass_opens_it_in_the_projects_own_repository_only(pushed):
    assert pushed.session(None, mode="bypass").call("create_pull_request", **TEXT).ok


def test_the_branch_has_to_be_pushed_first(pushed):
    pushed.commit("not pushed")
    result = pushed.session("allow_once").call("create_pull_request", **TEXT)
    assert not result.ok and "Push the branch first" in result.err
    assert not pushed.gh_calls()


def test_a_branch_that_moved_after_the_approval_opens_nothing(pushed):
    def approve(_prompt):
        pushed.commit("slipped in")
        return "allow_once"

    result = pushed.session(approve).call("create_pull_request", **TEXT)
    assert not result.ok and "The branch moved after the approval" in result.err
    assert not pushed.contacted


def test_the_text_cannot_be_rewritten_while_it_is_approved(pushed):
    caller = pushed.session(PermissionResponse("allow_once", {**TEXT, "body": "something else"}))
    assert not caller.call("create_pull_request", **TEXT).ok
    assert not pushed.contacted


def test_from_a_fork_to_the_original(pushed):
    pushed.git("remote", "add", "upstream", "https://example.test/original/app.git")
    pushed.git("update-ref", "refs/remotes/upstream/main", "refs/remotes/origin/main")
    caller = pushed.session("allow_once")
    assert caller.call("create_pull_request", **TEXT, base_remote="upstream").ok
    assert caller.prompts[0].publication["repository"] == "example.test/original/app"
    [call] = pushed.gh_calls()
    assert "repos/original/app/pulls" in call["argv"] and json.loads(call["body"])["head"] == "team:feature"


def test_bypass_asks_before_it_goes_to_another_repository(pushed):
    pushed.git("remote", "add", "upstream", "https://example.test/original/app.git")
    pushed.git("update-ref", "refs/remotes/upstream/main", "refs/remotes/origin/main")
    caller = pushed.session("deny", mode="bypass")
    assert not caller.call("create_pull_request", **TEXT, base_remote="upstream").ok
    assert len(caller.prompts) == 1 and not pushed.contacted


def test_an_existing_pull_request_is_named(pushed):
    pushed.gh_answers({"out": {"message": "Validation Failed", "errors": [{"message": "A pull request already exists"}]}, "code": 1},
                      {"out": [{"html_url": LINK}]})
    result = pushed.session("allow_once").call("create_pull_request", **TEXT)
    assert not result.ok and LINK in result.err


def test_when_gh_is_signed_out_the_user_gets_a_link(pushed):
    pushed.gh_answers({"out": None, "err": "gh: To get started, run: gh auth login", "code": 4})
    result = pushed.session("allow_once").call("create_pull_request", **TEXT)
    assert not result.ok and "https://example.test/team/app/compare/main...team%3Afeature?expand=1" in result.err


def test_without_gh_nobody_is_asked(pushed, monkeypatch):
    real = pushed.root / "only-git"
    real.mkdir()
    for name in ("git", "sh", "sed", "env"):
        (real / name).symlink_to(shutil.which(name))
    monkeypatch.setenv("PATH", str(real))
    caller = pushed.session("allow_once")
    result = caller.call("create_pull_request", **TEXT)
    assert not result.ok and "gh) is not installed" in result.err and not caller.prompts


def test_tokens_for_other_hosts_are_not_offered_to_the_remote(pushed, monkeypatch):
    monkeypatch.setenv("GH_ENTERPRISE_TOKEN", "for-another-host")
    monkeypatch.setenv("GH_HOST", "work.example")
    monkeypatch.setenv("GH_DEBUG", "api")
    assert pushed.session("allow_once").call("create_pull_request", **TEXT).ok
    [call] = pushed.gh_calls()
    assert not {"GH_ENTERPRISE_TOKEN", "GH_DEBUG", "GH_HOST"} & set(call["env"])


@pytest.mark.parametrize(("change", "message"), [
    ({"title": "two\nlines"}, "one line"),
    ({"title": "plain \u202etxet"}, "control or text-direction"),
    ({"body": "hidden \033[8mtext"}, "control or text-direction"),
    ({"body": "x" * 60_001}, "at most"),
    ({"base": "missing"}, "no local record"),
    ({"base": "feature"}, "cannot be the branch itself"),
    ({"base_remote": "nowhere"}, "no remote named"),
])
def test_requests_that_make_no_sense_never_ask(pushed, change, message):
    caller = pushed.session("allow_once")
    result = caller.call("create_pull_request", **{**TEXT, **change})
    assert not result.ok and message in result.err
    assert not caller.prompts and not pushed.contacted
