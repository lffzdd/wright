from __future__ import annotations

import subprocess

import pytest

from wright.application.workspace import clone
from wright.application.workspace.clone import CloneError, clone_repository


@pytest.mark.parametrize("address", ["", "--upload-pack=x", "ext::sh -c x", "file:///etc", "/tmp/x", "https://h/..", "git@h: x"])
def test_only_addresses_of_repositories_reach_git(address, tmp_path, monkeypatch):
    monkeypatch.setattr(clone.subprocess, "run", lambda *_a, **_k: pytest.fail("git ran"))
    with pytest.raises(CloneError) as refused:
        clone_repository(address, tmp_path)
    assert refused.value.display_code == "error.clone_address"


@pytest.mark.parametrize("address", ["https://github.com/o/shop.git", "git@github.com:o/shop.git", "ssh://git@h:22/o/shop/"])
def test_the_folder_is_named_after_the_repository(address, tmp_path, monkeypatch):
    ran = []

    def run(command, **options):
        ran.append((command, options["env"]))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(clone.subprocess, "run", run)
    assert clone_repository(address, tmp_path) == tmp_path / "shop"
    [(command, environment)] = ran
    assert command[-3:] == ["--", address, str(tmp_path / "shop")]
    assert environment["GIT_TERMINAL_PROMPT"] == "0" and "BatchMode" in environment["GIT_SSH_COMMAND"]


@pytest.mark.parametrize(("said", "code"), [
    ("fatal: could not read Username for 'https://github.com': terminal prompts disabled", "error.clone_sign_in"),
    ("git@github.com: Permission denied (publickey).", "error.clone_sign_in"),
    ("fatal: repository not found", "error.clone_failed"),
])
def test_what_went_wrong_is_told_apart(said, code, tmp_path, monkeypatch):
    monkeypatch.setattr(clone.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, 128, "", said))
    with pytest.raises(CloneError) as failed:
        clone_repository("https://github.com/o/shop", tmp_path)
    assert failed.value.display_code == code
    (tmp_path / "shop").mkdir()
    with pytest.raises(CloneError) as there:
        clone_repository("https://github.com/o/shop", tmp_path)
    assert there.value.display_code == "error.clone_exists"
