"""API keys in the system keychain: where they go, that moving loses none, and what happens when it does not open."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from wright.application.composition import runtime
from wright.application.settings.secrets import SecretsService
from wright.core.paths import wright_home
from wright.infrastructure.config import keychain as keychain_module
from wright.infrastructure.config.keychain import (
    KeychainError,
    LibraryKeychain,
    MacKeychain,
)
from wright.infrastructure.config.secret_store import UserSecretStore
from wright.infrastructure.runtime.host import person_environment

NAME, OTHER = "OPENAI_API_KEY", "TAVILY_API_KEY"


class Fake:
    id = "macos"

    def __init__(self):
        self.kept, self.reads, self.refuses, self.garbles = {}, 0, False, False

    def _check(self):
        if self.refuses:
            raise KeychainError("User interaction is not allowed.")

    def get(self, name):
        self._check()
        self.reads += 1
        return self.kept.get(name)

    def set(self, name, value):
        self._check()
        self.kept[name] = value[:3] if self.garbles else value

    def delete(self, name):
        self._check()
        self.kept.pop(name, None)


@pytest.fixture
def keychain(monkeypatch):
    fake = Fake()
    monkeypatch.setattr(keychain_module, "system_keychain", lambda: fake)
    monkeypatch.delenv(NAME, raising=False)
    monkeypatch.delenv(OTHER, raising=False)
    return fake


@pytest.fixture
def service(keychain):
    return SecretsService(UserSecretStore())


def _file() -> str:
    path = wright_home() / ".env"
    return path.read_text() if path.is_file() else ""


def _row(view, name=NAME):
    return next(row for row in view["secrets"] if row["name"] == name)


def test_a_new_key_goes_to_the_keychain_and_the_list_holds_only_its_name(service, keychain):
    view = service.set(NAME, "value-one")
    assert keychain.kept == {NAME: "value-one"} and "value-one" not in _file() and os.environ[NAME] == "value-one"
    assert _row(view)["source"] == "keychain" and (view["keychain"], view["storage"]) == ("macos", "keychain")
    listed = (wright_home() / "keychain.json").read_text()
    assert json.loads(listed)["keys"] == [NAME] and "value-one" not in listed
    # A command the person runs does not get it, as with the file.
    assert NAME not in person_environment()
    service.set(NAME, None)
    assert keychain.kept == {} and NAME not in os.environ and _row(service.describe())["source"] == "missing"


def test_without_a_keychain_or_when_it_is_switched_off_the_file_is_used(monkeypatch, keychain):
    off = SecretsService(UserSecretStore(prefer_keychain=lambda: False))
    assert _row(off.set(NAME, "value-one"))["source"] == "file" and keychain.kept == {}
    monkeypatch.setattr(keychain_module, "system_keychain", lambda: None)
    view = SecretsService(UserSecretStore()).set(OTHER, "value-two")
    assert _row(view, OTHER)["source"] == "file" and (view["keychain"], view["storage"]) == ("", "file")


@pytest.mark.parametrize("fault", ["refuses", "garbles"])
def test_a_keychain_that_fails_leaves_the_key_in_the_file(service, keychain, fault):
    setattr(keychain, fault, True)
    assert _row(service.set(NAME, "value-one"))["source"] == "file"
    assert "value-one" in _file() and os.environ[NAME] == "value-one"
    view = service.move("keychain")
    assert list(view["failed"]) == [NAME] and "value-one" in _file()
    assert UserSecretStore().stored()[NAME] == "value-one"


def test_keys_move_to_the_keychain_and_back(service, keychain):
    path = wright_home() / ".env"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# mine\n{NAME}=value-one\n{OTHER}=value-two\nWRIGHT_LOG_LEVEL=INFO\n")
    view = service.move("keychain")
    assert view["failed"] == {} and keychain.kept == {NAME: "value-one", OTHER: "value-two"}
    assert _file() == "# mine\nWRIGHT_LOG_LEVEL=INFO\n"
    view = service.move("file")
    assert view["failed"] == {} and keychain.kept == {} and _row(view)["source"] == "file"
    assert UserSecretStore().stored()[NAME] == "value-one"


def test_a_key_stays_in_a_keychain_that_does_not_open(service, keychain):
    service.set(NAME, "value-one")
    del os.environ[NAME]
    keychain.refuses = True
    UserSecretStore()._note(NAME, kept=True)  # another process changed something, so it is read again
    view = service.move("file")
    assert list(view["failed"]) == [NAME] and _file() == "" and keychain.kept == {NAME: "value-one"}
    row = _row(view)
    assert row["source"] == "keychain" and row["unreadable"]


def test_a_start_reads_the_keychain_only_when_it_holds_a_key(service, keychain):
    runtime.load_env()
    assert keychain.reads == 0
    service.set(NAME, "value-one")
    service.set(OTHER, "value-two")
    del os.environ[NAME]
    os.environ[OTHER] = "from the shell"
    runtime.load_env()
    assert (os.environ[NAME], os.environ[OTHER]) == ("value-one", "from the shell")
    assert _row(service.describe(), OTHER)["source"] == "env"
    reads = keychain.reads
    person_environment()
    runtime.load_env()
    assert keychain.reads == reads


def test_two_processes_saving_at_once_lose_no_name(keychain):
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda number: UserSecretStore(environ={}).write(f"KEY_{number}", "value"), range(24)))
    assert len(UserSecretStore().in_keychain()) == 24


def test_a_key_written_by_hand_in_the_file_wins(service, keychain):
    service.set(NAME, "old")
    (wright_home() / ".env").write_text(f"{NAME}=new\n")
    assert UserSecretStore().stored()[NAME] == "new" and UserSecretStore().place(NAME) == "file"


def test_the_library_is_used_through_the_store_of_the_system_only(monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(sys, "platform", "linux")
    own = type("Keyring", (), {"__module__": "keyring.backends.SecretService"})()
    plain = type("PlaintextKeyring", (), {"__module__": "keyrings.alt.file"})()
    for backends, id in (([plain, own], "linux"), ([plain], None)):
        chain = SimpleNamespace(backends=backends)
        monkeypatch.setattr(keychain_module, "keyring", SimpleNamespace(get_keyring=lambda chain=chain: chain))
        found = keychain_module.system_keychain()
        assert (found.id if found else None) == id

    def locked(*_):
        raise RuntimeError("locked")

    with pytest.raises(KeychainError, match="locked"):
        LibraryKeychain(SimpleNamespace(get_password=locked), "linux").get(NAME)


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS Keychain")
def test_the_keychain_of_macos_keeps_a_value_out_of_the_arguments(tmp_path, monkeypatch):
    path = tmp_path / "test.keychain-db"
    before = subprocess.run(["security", "list-keychains"], capture_output=True, text=True).stdout
    subprocess.run(["security", "create-keychain", "-p", "x", str(path)], check=True)
    try:
        assert subprocess.run(["security", "list-keychains"], capture_output=True, text=True).stdout == before
        seen = []
        run = subprocess.run
        monkeypatch.setattr(subprocess, "run", lambda words, **rest: seen.append(words) or run(words, **rest))
        store = MacKeychain(path)
        assert store.get(NAME) is None
        for value in ("sk-first", 'odd "value" $(x) \\'):
            store.set(NAME, value)
            assert store.get(NAME) == value
        assert not any("sk-first" in word or b"sk-first".hex() in word for words in seen for word in words)
        store.delete(NAME)
        store.delete(NAME)
        assert store.get(NAME) is None
        with pytest.raises(KeychainError, match="too long"):
            store.set(NAME, "x" * 3000)
    finally:
        subprocess.run(["security", "delete-keychain", str(path)], check=False)
