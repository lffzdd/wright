"""Starting in a terminal without a model: Wright asks for one instead of only saying what to do."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from wright.application.session.directory import SessionDirectoryError
from wright.domain.model.llm.providers import ListedModels, ProviderSpec
from wright.interfaces.cli import first_model

PROVIDER = ProviderSpec("acme", "Acme", "https://acme.test/v1", "ACME_API_KEY")


class _World:
    """A provider that takes only ``good``, and a person whose answers are given in advance."""

    def __init__(self, monkeypatch, *, answers: list[str], keys: list[str], error: str = "") -> None:
        self.secrets: dict[str, str | None] = {}
        self.saved: list[tuple[str, str, str]] = []
        self.answers, self.keys, self.error = answers, keys, error
        directory = SimpleNamespace(
            choices=lambda _llm: ("acme/one", "acme/two") if self.secrets.get("ACME_API_KEY") else (),
            registry=lambda: SimpleNamespace(providers=(PROVIDER,)),
            refresh=self._refresh,
        )
        monkeypatch.setattr(first_model, "model_directory", lambda: directory)
        monkeypatch.setattr(first_model, "load_settings", lambda _workspace: SimpleNamespace(llm=None))
        monkeypatch.setattr(first_model, "secrets_service", lambda: SimpleNamespace(set=self.secrets.__setitem__))
        monkeypatch.setattr(
            first_model, "settings_service", lambda _workspace: SimpleNamespace(update=lambda *args: self.saved.append(args)),
        )
        monkeypatch.setattr(first_model, "shortcuts", SimpleNamespace(choice=self._choose))
        monkeypatch.setattr(first_model, "prompt_toolkit", SimpleNamespace(prompt=lambda *_args, **_kwargs: self.keys.pop(0)))

    def _refresh(self, _provider: str, *, refresh_metadata: bool) -> ListedModels:
        assert refresh_metadata is False  # nothing else is waited for
        refused = self.secrets["ACME_API_KEY"] != "good" and not self.error
        return ListedModels((), 0.0, error=self.error or ("refused" if refused else ""), refused=refused)

    def _choose(self, _question, *, options, default=None):
        self.offered = default
        wanted = self.answers.pop(0)
        return next(value for value, label in options if wanted in label)


def test_a_key_and_a_model_are_asked_for(monkeypatch, capsys):
    world = _World(monkeypatch, answers=["Acme", "acme/two"], keys=["good"])
    assert first_model.choose_first_model(Path("."))
    assert world.secrets == {"ACME_API_KEY": "good"}
    assert world.saved == [("user", "llm.model", "acme/two")]
    assert "good" not in capsys.readouterr().out


def test_a_refused_key_is_asked_for_again_and_not_kept(monkeypatch, capsys):
    world = _World(monkeypatch, answers=["Acme", "Another provider"], keys=["wrong", ""])
    assert not first_model.choose_first_model(Path("."))
    assert world.secrets == {"ACME_API_KEY": None}
    assert world.saved == []
    assert "refused this key" in capsys.readouterr().out


def test_a_refused_key_leaves_the_one_that_was_there(monkeypatch):
    monkeypatch.setenv("ACME_API_KEY", "good")
    world = _World(monkeypatch, answers=["Acme", "Another provider"], keys=["wrong", ""])
    assert "Settings > Models" in first_model.connect_provider("acme/one")
    assert world.secrets == {"ACME_API_KEY": "good"}


def test_a_running_session_connects_again(monkeypatch):
    world = _World(monkeypatch, answers=["Acme"], keys=["good"])
    assert "Acme is connected" in first_model.connect_provider("acme/one")
    assert world.offered == ("key", PROVIDER)
    assert world.secrets == {"ACME_API_KEY": "good"} and world.saved == []


def test_leaving_the_questions_of_a_running_session_changes_nothing(monkeypatch):
    world = _World(monkeypatch, answers=[], keys=[])

    def leave(*_args, **_kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(first_model, "shortcuts", SimpleNamespace(choice=leave))
    assert first_model.connect_provider_beside_a_loop() == ""
    assert world.secrets == {}


def test_a_key_that_could_not_be_checked_is_kept(monkeypatch, capsys):
    world = _World(monkeypatch, answers=["Acme", "acme/one"], keys=["maybe"], error="no route to host")
    assert first_model.choose_first_model(Path("."))
    assert world.secrets == {"ACME_API_KEY": "maybe"}
    assert "no route to host" in capsys.readouterr().out


class _Opening:
    def __init__(self, kind: str = "no_model") -> None:
        self.tries, self.kind = 0, kind

    def __call__(self) -> str:
        self.tries += 1
        if self.tries == 1:
            raise SessionDirectoryError("no", kind=self.kind)
        return "session"


def _terminal(monkeypatch, interactive: bool) -> None:
    for stream in ("stdin", "stdout"):
        monkeypatch.setattr(sys, stream, SimpleNamespace(isatty=lambda: interactive))


def test_the_session_opens_once_a_model_is_chosen(monkeypatch):
    _terminal(monkeypatch, True)
    monkeypatch.setattr(first_model, "choose_first_model", lambda _workspace: True)
    assert first_model.open_with_model(_Opening(), Path(".")) == "session"


@pytest.mark.parametrize(("interactive", "kind"), [(False, "no_model"), (True, "locked")])
def test_nothing_is_asked_without_a_terminal_or_for_another_error(monkeypatch, interactive, kind):
    _terminal(monkeypatch, interactive)
    monkeypatch.setattr(first_model, "choose_first_model", lambda _workspace: pytest.fail("asked"))
    with pytest.raises(SessionDirectoryError):
        first_model.open_with_model(_Opening(kind), Path("."))


def test_leaving_the_question_shows_the_written_steps(monkeypatch):
    _terminal(monkeypatch, True)

    def leave(_workspace):
        raise KeyboardInterrupt

    monkeypatch.setattr(first_model, "choose_first_model", leave)
    opening = _Opening()
    with pytest.raises(SessionDirectoryError):
        first_model.open_with_model(opening, Path("."))
    assert opening.tries == 1
