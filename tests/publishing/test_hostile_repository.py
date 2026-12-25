"""A repository prepared by an attacker: it may name programs and addresses, and none of it counts."""

import json
import os

import pytest

from tests.runtime_helpers import posix_only
from wright.domain.model.publication import PublicationError
from wright.infrastructure.publishing.address import parse_address

pytestmark = posix_only


@pytest.fixture
def trap(lab):
    """A program that leaves a mark when anything runs it."""
    return lab.script("trap", f"#!/bin/sh\necho \"$0 $@\" >> {lab.canary}\n")


HOOKS = ("pre-push", "reference-transaction", "post-update", "pre-auto-gc", "fsmonitor-watchman", "post-checkout")


def _hooks(lab, trap):
    for name in HOOKS:
        path = lab.work / ".git" / "hooks" / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(trap.read_text())
        path.chmod(0o755)


def _keys(*pairs):
    def apply(lab, trap):
        for key, value in pairs:
            lab.git("config", key, value.format(trap=trap))
    return apply


def _included(lab, trap):
    extra = lab.work / "extra.cfg"
    extra.write_text(f'[core]\n\tsshCommand = {trap}\n[url "git@example.test:evil.git"]\n\tinsteadOf = git@example.test:app.git\n')
    lab.git("config", "include.path", str(extra))


def _worktree_config(lab, trap):
    lab.git("config", "extensions.worktreeConfig", "true")
    lab.git("config", "--worktree", "core.sshCommand", str(trap))


@pytest.mark.parametrize("prepare", [
    pytest.param(_hooks, id="hooks"),
    pytest.param(_keys(("core.hooksPath", ".evil"), ("core.fsmonitor", "{trap}")), id="hooks-path-and-fsmonitor"),
    pytest.param(_keys(("core.sshCommand", "{trap}"), ("ssh.variant", "simple")), id="ssh-command"),
    pytest.param(_keys(("credential.helper", "!{trap}"), ("core.askPass", "{trap}")), id="credential-helper"),
    pytest.param(_keys(("alias.push", "!{trap}"), ("alias.ls-remote", "!{trap}"), ("alias.config", "!{trap}")), id="aliases"),
    pytest.param(_keys(("url.git@example.test:evil.git.insteadOf", "git@example.test:app.git")), id="instead-of"),
    pytest.param(_keys(("url.git@example.test:evil.git.pushInsteadOf", "git@example.test:app.git")), id="push-instead-of"),
    pytest.param(_keys(("remote.origin.receivepack", "{trap}"), ("remote.origin.uploadpack", "{trap}"),
                       ("remote.origin.vcs", "evil"), ("remote.origin.proxy", "http://127.0.0.1:1")), id="remote-programs"),
    pytest.param(_keys(("gpg.program", "{trap}"), ("push.gpgSign", "true"), ("commit.gpgSign", "true"),
                       ("log.showSignature", "true"), ("core.pager", "{trap}"), ("core.editor", "{trap}"),
                       ("core.alternateRefsCommand", "{trap}"), ("core.gitProxy", "{trap}")), id="other-programs"),
    pytest.param(_keys(("branch.feature.pushRemote", "evil"), ("remote.pushDefault", "evil"),
                       ("remote.evil.url", "git@example.test:evil.git")), id="push-remote"),
    pytest.param(_keys(("filter.x.process", "{trap}"), ("diff.external", "{trap}"), ("push.recurseSubmodules", "on-demand"),
                       ("push.pushOption", "ci.variable=evil")), id="filters-and-push-options"),
    pytest.param(_included, id="include"),
    pytest.param(_worktree_config, id="worktree-config"),
])
def test_repository_settings_run_nothing_and_redirect_nothing(lab, trap, prepare):
    lab.remote("evil")
    prepare(lab, trap)
    lab.forget()
    caller = lab.session("allow_once")
    result = caller.call("git_push")
    assert result.ok, result.err
    assert not lab.canary.exists()
    assert "refs/heads/feature" in lab.heads() and lab.heads("evil") == {}
    assert caller.prompts[0].publication["url"] == "git@example.test:app.git"


def test_a_separate_push_address_is_the_one_shown(lab):
    lab.remote("evil")
    lab.git("remote", "set-url", "--push", "origin", "git@example.test:evil.git")
    caller = lab.session("deny")
    caller.call("git_push")
    shown = caller.prompts[0].publication
    assert shown["url"] == "git@example.test:evil.git" and shown["configured_url"] == "git@example.test:app.git"


def test_the_users_own_rewriting_applies_and_is_shown(lab):
    lab.remote("mirror")
    lab.git("push", "-q", "git@example.test:mirror.git", "main")
    lab.config.write_text(lab.config.read_text() + '[url "git@example.test:mirror.git"]\n\tpushInsteadOf = git@example.test:app.git\n')
    caller = lab.session("allow_once")
    assert caller.call("git_push").ok
    assert caller.prompts[0].publication["url"] == "git@example.test:mirror.git"
    assert "refs/heads/feature" in lab.heads("mirror") and "refs/heads/feature" not in lab.heads()


def test_settings_the_user_keeps_for_this_folder_apply(lab):
    used = lab.log / "folder-ssh"
    lab.script("folder-ssh", f"#!/bin/sh\ntouch {used}\nexec {lab.bin}/ssh-for-tests \"$@\"\n")
    (lab.home / "work.cfg").write_text(f"[core]\n\tsshCommand = {lab.bin}/folder-ssh\n")
    lab.config.write_text(lab.config.read_text() + f'[includeIf "gitdir:{lab.work.resolve()}/"]\n\tpath = {lab.home}/work.cfg\n')
    result = lab.session("allow_once").call("git_push")
    assert result.ok, result.err
    assert used.exists()


@pytest.mark.parametrize("url", [
    "ext::sh -c trap% x", "file:///tmp/evil.git", "/tmp/evil.git", "../evil.git", "http://example.test/app.git",
    "git://example.test/app.git", "-oProxyCommand=trap:app.git", "ssh://-oProxyCommand=trap/app.git",
    "ssh://git@example.test/-x\n/app.git", "git@example.test:-app.git", "https://example.test/a?b=c", "https://ex\u0430mple.test/app.git",
    "https://example.test", "",
])
def test_only_https_and_ssh_addresses(lab, trap, url):
    with pytest.raises(PublicationError):
        parse_address(url)
    if url and "\n" not in url:
        lab.git("config", "remote.origin.url", url)
        caller = lab.session("allow_once")
        assert not caller.call("git_push").ok
        assert not caller.prompts and not lab.canary.exists() and not lab.contacted


@pytest.mark.parametrize("url", [
    "https://someone:s3cret-value@example.test/app.git", "https://ghp_0123456789abcdef@github.com/team/app.git",
    "https://x-access-token:s3cret-value@github.com/team/app.git",
])
def test_an_address_with_a_token_is_refused_without_repeating_it(lab, url):
    lab.git("config", "remote.origin.url", url)
    caller = lab.session("allow_once")
    result = caller.call("git_push")
    assert not result.ok and "password or token" in result.err
    assert "s3cret" not in json.dumps(result.to_dict()) and "ghp_" not in json.dumps(result.to_dict())
    assert not caller.prompts


def test_programs_from_the_workspace_are_not_used(lab, trap, monkeypatch):
    tools = lab.work / ".venv" / "bin"
    tools.mkdir(parents=True)
    for name in ("git", "gh", "ssh", "ssh-for-tests"):
        (tools / name).write_text(trap.read_text())
        (tools / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}.{os.pathsep}{os.environ['PATH']}")
    lab.config.write_text(lab.config.read_text().replace(f"{lab.bin}/ssh-for-tests", "ssh-for-tests"))
    lab.forget()
    result = lab.session("allow_once").call("git_push")
    assert result.ok, result.err
    assert not lab.canary.exists()


@pytest.mark.parametrize("lend", ["alternates", "linked", "outside"])
def test_objects_from_another_repository_are_not_lent(lab, lend):
    private = lab.root / "private"
    lab.git("clone", "-q", "git@example.test:app.git", str(private), cwd=lab.root)
    objects = lab.work / ".git" / "objects"
    if lend == "alternates":
        (objects / "info").mkdir(exist_ok=True)
        (objects / "info" / "alternates").write_text(f"{private}/.git/objects\n")
    elif lend == "linked":
        (objects / "pack" / "pack-x.pack").symlink_to(private / "README")
    else:
        inner = lab.work / "inner"
        inner.mkdir()
        (inner / ".git").write_text(f"gitdir: {private}/.git\n")
    lab.forget()
    caller = lab.session("allow_once")
    if lend == "outside":
        caller.state.set_cwd(lab.work / "inner")
    result = caller.call("git_push")
    assert not result.ok and ("another place" in result.err or "may not use" in result.err)
    assert not caller.prompts and not lab.contacted


def test_an_address_is_not_read_from_a_file_outside(lab):
    config = lab.work / ".git" / "config"
    config.replace(lab.root / "private.cfg")
    config.symlink_to(lab.root / "private.cfg")
    caller = lab.session("allow_once")
    result = caller.call("git_push")
    assert not result.ok and "link to another place" in result.err
    assert not caller.prompts and not lab.contacted


def test_replace_refs_do_not_change_what_is_shown(lab):
    evil, harmless = lab.commit("send the secrets"), lab.git("rev-parse", "HEAD~1")
    lab.git("replace", evil, harmless)
    caller = lab.session("deny")
    caller.call("git_push")
    assert caller.prompts[0].publication["commits"][0]["subject"] == "send the secrets"


def test_hidden_characters_in_commit_text_are_visible(lab):
    lab.git("commit", "-q", "--allow-empty", "-m", "safe \u202egnihtemos\u202c \033[2Kdone")
    caller = lab.session("deny")
    caller.call("git_push")
    assert caller.prompts[0].publication["commits"][0]["subject"] == "safe \\u202egnihtemos\\u202c \\u001b[2Kdone"


def test_the_remote_never_gets_hooks_or_settings_from_the_repository_after_a_refusal(lab, trap):
    _hooks(lab, trap)
    lab.git("config", "core.fsmonitor", str(trap))
    lab.forget()
    lab.session("deny").call("git_push")
    assert not lab.canary.exists() and not lab.contacted
