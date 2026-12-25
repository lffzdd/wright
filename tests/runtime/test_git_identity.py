"""The Git identity a sandboxed command gets."""

import os
import subprocess

import pytest

from wright.infrastructure.runtime.sandbox_profile import (
    trust_repositories,
    write_git_identity,
)


@pytest.fixture
def user(tmp_path, monkeypatch):
    home = tmp_path / "user"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("GIT_CONFIG_GLOBAL", raising=False)
    return home


@pytest.fixture
def temporary(tmp_path):
    home = tmp_path / "temporary"
    home.mkdir()
    return home


def value(home, key):
    return subprocess.run(["git", "config", "--file", str(home / ".gitconfig"), key],
                          capture_output=True, text=True, encoding="utf-8").stdout.strip()


def test_only_name_and_email_are_passed_on(user, temporary, tmp_path):
    (user / ".gitconfig").write_text(
        '[user]\n\tname = Zoë 王; x # y\n\tname = "Zoë 王 # 1"\n\temail = z@example.com\n\tsigningkey = secret\n'
        '[credential]\n\thelper = "!evil"\n[core]\n\thooksPath = /evil\n', encoding="utf-8")
    write_git_identity(temporary, tmp_path)
    assert value(temporary, "user.name") == "Zoë 王 # 1"
    assert value(temporary, "user.email") == "z@example.com"
    text = (temporary / ".gitconfig").read_text(encoding="utf-8")
    assert "secret" not in text and "evil" not in text


def test_the_identity_of_the_projects_folder_is_used(user, temporary, tmp_path):
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", str(work)], check=True)
    (user / "work.inc").write_text("[user]\n\temail = work@example.com\n")
    (user / ".gitconfig").write_text(
        f'[user]\n\tname = A\n\temail = home@example.com\n[includeIf "gitdir:{work.resolve().as_posix()}/"]\n\tpath = work.inc\n')
    write_git_identity(temporary, work)
    assert value(temporary, "user.email") == "work@example.com"


@pytest.mark.parametrize("config", [None, "[core]\n\teditor = vi\n", "not a config [", '[user]\n\tname = "a\\"b"\n'])
def test_without_a_usable_identity_nothing_is_written(user, temporary, tmp_path, config):
    if config is not None:
        (user / ".gitconfig").write_text(config)
    write_git_identity(temporary, tmp_path)
    assert not (temporary / ".gitconfig").exists()


def test_git_in_a_command_trusts_the_repositories_of_the_user(tmp_path):
    # Git's own switch for its tests: every folder counts as somebody else's.
    # The machine may trust all folders already, as GitHub's runners do.
    env = {**os.environ, "GIT_TEST_ASSUME_DIFFERENT_OWNER": "1", "GIT_CONFIG_COUNT": "1",
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_CONFIG_KEY_0": "user.name", "GIT_CONFIG_VALUE_0": "kept"}
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)

    def git(*args):
        return subprocess.run(["git", *args], cwd=tmp_path, env=env, capture_output=True, text=True)

    assert "dubious ownership" in git("status").stderr
    trust_repositories(env)
    assert git("status").returncode == 0
    assert git("config", "user.name").stdout.strip() == "kept"
