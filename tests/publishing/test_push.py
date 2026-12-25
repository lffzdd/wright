"""``git_push``: what the user sees is what the remote gets."""

import json
import os
import time

import pytest

from tests.runtime_helpers import posix_only
from wright.application.execution.roles import tools_for_role
from wright.domain.model.publication import PublicationError, PublicationRequest
from wright.domain.policy.permission.settings import PermissionRule
from wright.infrastructure.publishing import GitPublisher
from wright.infrastructure.tools.publish_tools import publish_tools

pytestmark = posix_only


def test_push_shows_everything_and_sends_exactly_that(lab):
    second = lab.commit("finish the feature")
    caller = lab.session("allow_once")
    result = caller.call("git_push")

    assert result.ok, result.err
    assert lab.heads()["refs/heads/feature"] == second
    shown = caller.prompts[0].publication
    assert shown["url"] == "git@example.test:app.git" and shown["remote"] == "origin"
    assert (shown["branch"], shown["commit"], shown["new_branch"]) == ("feature", second, True)
    assert [item["subject"] for item in shown["commits"]] == ["finish the feature", "add the feature"]
    assert shown["commit_count"] == 2
    for text in (second, "feature", "git@example.test:app.git", "finish the feature", "add the feature"):
        assert text in caller.prompts[0].preview
    assert result.data["pushed"] and result.data["commit"] == second


def test_nothing_is_contacted_before_the_answer(lab):
    contacted = []
    lab.session(lambda _prompt: contacted.append(lab.contacted) or "deny").call("git_push")
    assert contacted == [False]


@pytest.mark.parametrize("answer", ["deny", "", "allow_session_rule", None])
def test_refusal_sends_nothing(lab, answer):
    result = lab.session(answer).call("git_push")
    assert not result.ok
    assert "refs/heads/feature" not in lab.heads() and not lab.contacted


def test_a_failing_approval_sends_nothing(lab):
    def broken(_prompt):
        raise RuntimeError("window closed")

    assert not lab.session(broken).call("git_push").ok
    assert not lab.contacted


def test_allowing_once_asks_again_next_time(lab):
    caller = lab.session("allow_once")
    assert caller.call("git_push").ok
    lab.commit("one more")
    assert caller.call("git_push").ok
    assert len(caller.prompts) == 2
    # The second list starts from what the first push sent, without any fetch.
    assert [item["subject"] for item in caller.prompts[1].publication["commits"]] == ["one more"]


@pytest.mark.parametrize("lifetime", ["session", "project"])
def test_a_destination_can_be_remembered(lab, lifetime):
    caller = lab.session(f"allow_{lifetime}_publication")
    assert caller.call("git_push").ok
    assert [choice.id for choice in caller.prompts[0].choices] == [
        "allow_once", "allow_session_publication", "allow_project_publication", "deny"]
    lab.git("switch", "-qc", "another")
    lab.commit("one more")
    second = lab.session("deny") if lifetime == "project" else caller
    assert second.call("git_push").ok
    assert len(caller.prompts) == 1 and (second is caller or not second.prompts)
    assert "refs/heads/another" in lab.heads()


def test_a_remembered_destination_covers_nothing_else(lab):
    lab.remote("other")
    caller = lab.session("allow_project_publication")
    assert caller.call("git_push").ok
    lab.commit("one more")
    lab.git("remote", "add", "elsewhere", "git@example.test:other.git")
    caller.answer = "deny"
    assert not caller.call("git_push", remote="elsewhere").ok
    lab.git("remote", "set-url", "origin", "git@example.test:other.git")
    assert not caller.call("git_push").ok
    assert len(caller.prompts) == 3 and "refs/heads/feature" not in lab.heads("other")


def test_a_revoked_destination_asks_again(lab):
    caller = lab.session("allow_session_publication")
    assert caller.call("git_push").ok
    caller.state.authorization.replace_rules(())
    caller.service._repository.write_session(caller.state.session_id, ())
    lab.commit("one more")
    caller.answer = "deny"
    assert not caller.call("git_push").ok and len(caller.prompts) == 2


@pytest.mark.parametrize("rule", ["shell(git push*)", "git_push"])
def test_an_ask_rule_comes_before_what_was_remembered(lab, rule):
    caller = lab.session("allow_project_publication")
    assert caller.call("git_push").ok
    lab.commit("one more")
    caller.service._repository.add_restriction(rule, "ask", "user")
    caller.answer = "deny"
    assert not caller.call("git_push").ok and len(caller.prompts) == 2


def test_a_general_rule_for_the_tool_does_not_answer(lab):
    caller = lab.session("deny")
    caller.state.authorization.add_rule(PermissionRule("git_push", kind="tool", id="mine"))
    assert not caller.call("git_push").ok
    assert len(caller.prompts) == 1 and not lab.contacted


def test_bypass_pushes_to_the_projects_own_origin(lab):
    caller = lab.session(None, mode="bypass")
    result = caller.call("git_push")
    assert result.ok, result.err
    assert not caller.prompts and "refs/heads/feature" in lab.heads()


def test_bypass_asks_for_every_other_repository(lab):
    lab.remote("other")
    lab.git("remote", "add", "elsewhere", "git@example.test:other.git")
    nested = lab.work / "nested"
    lab.git("clone", "-q", "git@example.test:app.git", str(nested))
    lab.commit("planted", cwd=nested)
    lab.forget()
    caller = lab.session("deny", mode="bypass")
    assert not caller.call("git_push", remote="elsewhere").ok
    caller.state.set_cwd(nested)
    assert not caller.call("git_push").ok
    assert len(caller.prompts) == 2 and not lab.contacted


@pytest.mark.parametrize("prepare", ["link", "file"])
def test_bypass_asks_when_the_git_folder_is_a_stand_in(lab, prepare):
    kept = lab.work / "kept"
    (lab.work / ".git").rename(kept)
    if prepare == "link":
        (lab.work / ".git").symlink_to(kept)
    else:
        (lab.work / ".git").write_text(f"gitdir: {kept}\n")
    caller = lab.session("deny", mode="bypass")
    assert not caller.call("git_push").ok
    assert len(caller.prompts) == 1 and not lab.contacted


def test_without_a_person_it_is_refused(lab):
    assert not lab.session(None).call("git_push").ok
    assert not lab.contacted


def test_plan_mode_refuses_without_asking(lab):
    caller = lab.session("allow_once", mode="plan")
    assert not caller.call("git_push").ok
    assert not caller.prompts


def test_only_the_main_agent_has_the_tools():
    assert tools_for_role(publish_tools, "child") == [] and tools_for_role(publish_tools, "durable") == []


@pytest.mark.parametrize("rule", ["shell(git push*)", "network(example.test)", "git_push"])
def test_deny_rules_for_the_command_or_the_host_apply(lab, rule):
    caller = lab.session("allow_once")
    caller.service._repository.add_restriction(rule, "deny", "user")
    assert not caller.call("git_push").ok
    assert not caller.prompts and not lab.contacted


@pytest.mark.parametrize("change", ["commit", "switch", "address", "push_address"])
def test_a_change_after_the_approval_stops_the_push(lab, change):
    lab.remote("other")

    def approve(_prompt):
        if change == "commit":
            lab.commit("slipped in")
        elif change == "switch":
            lab.git("switch", "-qc", "different")
        elif change == "address":
            lab.git("remote", "set-url", "origin", "git@example.test:other.git")
        else:
            lab.git("remote", "set-url", "--push", "origin", "git@example.test:other.git")
        return "allow_once"

    result = lab.session(approve).call("git_push")
    assert not result.ok and "after the approval" in result.err
    assert not lab.contacted and lab.heads("other") == {}


def test_no_force_push(lab):
    assert lab.session("allow_once").call("git_push").ok
    lab.git("commit", "-q", "--amend", "-m", "rewritten")
    before = lab.heads()
    caller = lab.session("allow_once")
    result = caller.call("git_push")
    assert not result.ok and "never force-pushes" in result.err
    # Also when this process has no memory of the first push and learns it from the remote.
    lab.publisher = GitPublisher()
    result = lab.session("allow_once").call("git_push")
    assert not result.ok and "never force-pushes" in result.err
    assert lab.heads() == before


def test_only_the_branch_is_pushed(lab):
    lab.git("tag", "v1")
    lab.git("tag", "-a", "v2", "-m", "annotated")
    lab.git("branch", "private")
    lab.config.write_text(lab.config.read_text() + "[push]\n\tfollowTags = true\n\tdefault = matching\n")
    lab.git("config", "remote.origin.push", "+refs/*:refs/*")
    lab.git("config", "remote.origin.mirror", "true")
    assert lab.session("allow_once").call("git_push").ok
    assert set(lab.heads()) == {"refs/heads/main", "refs/heads/feature"}


def test_commits_the_local_record_hides_are_not_sent_unseen(lab):
    hidden = lab.commit("hidden commit")
    lab.commit("harmless commit")
    lab.git("update-ref", "refs/remotes/origin/main", hidden)
    caller = lab.session("allow_once")
    result = caller.call("git_push")
    assert not result.ok and "more commits than the approval listed" in result.err
    assert "refs/heads/feature" not in lab.heads()
    # Asking again shows them.
    assert caller.call("git_push").ok
    assert "hidden commit" in [item["subject"] for item in caller.prompts[1].publication["commits"]]


def test_a_base_branch_that_moved_on_is_no_obstacle(lab):
    other = lab.root / "colleague"
    lab.git("clone", "-q", "git@example.test:app.git", str(other), cwd=lab.root)
    lab.commit("someone else's work", cwd=other)
    lab.git("push", "-q", "origin", "main", cwd=other)
    caller = lab.session("allow_once")
    result = caller.call("git_push")
    assert result.ok, result.err
    assert caller.prompts[0].publication["commit_count"] == 1


def test_first_push_to_an_empty_remote_counts_every_commit(lab):
    lab.remote("empty")
    lab.git("remote", "add", "fresh", "git@example.test:empty.git")
    for number in range(55):
        lab.git("commit", "-q", "--allow-empty", "-m", f"step {number}")
    caller = lab.session("allow_once")
    assert caller.call("git_push", remote="fresh").ok
    shown = caller.prompts[0].publication
    assert shown["commit_count"] == 57 and len(shown["commits"]) == 50
    assert "and 7 older ones" in caller.prompts[0].preview


def test_shallow_clone_and_linked_worktree_can_push(lab):
    lab.git("push", "-q", "origin", "feature")
    shallow = lab.root / "shallow"
    lab.git("clone", "-q", "--depth=1", "--branch=feature", "git@example.test:app.git", str(shallow), cwd=lab.root)
    lab.work = shallow
    lab.git("switch", "-qc", "from-shallow")
    pushed = lab.commit("on a shallow clone")
    assert lab.session("allow_once").call("git_push").ok
    assert lab.heads()["refs/heads/from-shallow"] == pushed

    lab.git("worktree", "add", "-q", "-b", "tree", str(shallow / "trees" / "one"))
    pushed = lab.commit("in a worktree", cwd=shallow / "trees" / "one")
    caller = lab.session("allow_once")
    caller.state.set_cwd(shallow / "trees" / "one")
    assert caller.call("git_push").ok
    assert lab.heads()["refs/heads/tree"] == pushed


@pytest.mark.parametrize(("prepare", "message"), [
    (lambda lab: lab.git("switch", "-q", "--detach"), "detached"),
    (lambda lab: lab.git("remote", "remove", "origin"), "no remote named"),
    (lambda lab: lab.git("switch", "-q", "main"), "nothing to push"),
])
def test_what_cannot_be_pushed_never_asks(lab, prepare, message):
    prepare(lab)
    caller = lab.session("allow_once")
    result = caller.call("git_push")
    assert not result.ok and message in result.err and not caller.prompts


def test_a_rejected_push_reports_why(lab):
    hook = lab.remotes / "app.git" / "hooks" / "pre-receive"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\necho 'policy says \033[31mno'\nexit 1\n")
    hook.chmod(0o755)
    result = lab.session("allow_once").call("git_push")
    assert not result.ok and "policy says no" in result.err
    assert "refs/heads/feature" not in lab.heads()


def test_credentials_stay_out_of_results_and_prompts(lab, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "ghp_not-a-real-token-0001")
    lab.script("ssh-for-tests", "#!/bin/sh\necho \"denied for $GH_TOKEN\" >&2\nexit 255\n")
    caller = lab.session("allow_once")
    result = caller.call("git_push")
    assert not result.ok and "denied for ***" in result.err
    assert "ghp_not" not in json.dumps([result.to_dict(), caller.prompts[0].to_dict()])


def test_stopping_the_call_ends_the_push(lab):
    """The user presses stop while the remote hangs."""
    child = lab.log / "child"
    lab.script("ssh-for-tests", f"#!/bin/sh\necho $$ > {child}\nexec sleep 60\n")
    publication = lab.publisher.plan(PublicationRequest("push"), cwd=lab.work, roots=(lab.work,))
    started = time.monotonic()
    with pytest.raises(PublicationError, match="stopped before it finished"):
        lab.publisher.publish(publication, cwd=lab.work, roots=(lab.work,), cancelled=child.exists)
    assert time.monotonic() - started < 20
    with pytest.raises(ProcessLookupError):
        os.kill(int(child.read_text()), 0)
