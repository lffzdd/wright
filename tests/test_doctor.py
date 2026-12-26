"""``wright --doctor`` names what keeps this installation from working."""

import sys

import pytest

from tests.model_helpers import use_local_provider
from wright import launch
from wright import main as entry
from wright.application.composition import doctor
from wright.core.paths import project_mcp_config_path, user_settings_path
from wright.domain.model.settings import SETTING_SPECS


@pytest.fixture
def ready(tmp_path, monkeypatch):
    for spec in SETTING_SPECS:
        for name in spec.env:
            monkeypatch.delenv(name, raising=False)
    use_local_provider(monkeypatch, models=("m",))
    monkeypatch.setenv("OPENAI_MODEL", "local/m")
    monkeypatch.setattr(doctor, "sandbox_status", lambda: {"provider": "Test", "available": True, "state": "ready", "detail": ""})
    (tmp_path / "project" / ".git").mkdir(parents=True)
    return tmp_path / "project"


def _found(project, status):
    return {check.name: check.detail for check in doctor.diagnose(project) if check.status == status}


def test_a_ready_installation_has_no_errors(ready):
    assert _found(ready, doctor.ERROR) == {}
    assert _found(ready, doctor.OK)["model"].startswith("local/m")


def test_each_problem_is_named_and_does_not_hide_the_others(ready, monkeypatch):
    monkeypatch.setenv("OPENAI_MODEL", "nowhere/x")
    monkeypatch.setattr(doctor, "sandbox_status", lambda: {"provider": "Test", "available": False, "state": "missing", "detail": "install it"})
    broken = project_mcp_config_path(ready)
    broken.parent.mkdir(parents=True)
    broken.write_text("{", encoding="utf-8")
    errors = _found(ready, doctor.ERROR)
    assert set(errors) == {"model", "sandbox", "mcp"}
    assert "install it" in errors["sandbox"] and str(broken) in errors["mcp"]


def test_unreadable_settings_are_reported(ready):
    user_settings_path().parent.mkdir(parents=True, exist_ok=True)
    user_settings_path().write_text("[]", encoding="utf-8")
    assert "settings" in _found(ready, doctor.ERROR)


def test_the_exit_code_tells_whether_something_must_be_fixed(ready, monkeypatch, capsys):
    monkeypatch.setattr(launch, "load_env", lambda *_: None)
    monkeypatch.setattr(sys, "argv", ["wright", "--doctor", "--workspace", str(ready)])
    with pytest.raises(SystemExit) as caught:
        entry.main()
    assert caught.value.code == 0
    monkeypatch.setenv("OPENAI_MODEL", "nowhere/x")
    with pytest.raises(SystemExit) as caught:
        entry.main()
    assert caught.value.code == 1
    assert "nowhere/x" in capsys.readouterr().out
