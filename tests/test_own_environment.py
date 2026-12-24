"""Wright started from its own checkout must not lend its environment to other projects."""

import os
import sys
from pathlib import Path

import pytest

from wright.core import own_environment
from wright.core.own_environment import leave_own_environment

BIN = "Scripts" if os.name == "nt" else "bin"


def environment(path: Path) -> Path:
    (path / BIN).mkdir(parents=True)
    (path / "pyvenv.cfg").write_text("")
    return path


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    root = tmp_path / "wright"
    monkeypatch.setattr(own_environment, "_PACKAGE", (root / "src/wright").resolve())
    environment(root / ".venv")
    return root


def leave(own, workspace, *others):
    environ = {"PATH": os.pathsep.join([str(own / BIN), *map(str, others), str(Path(sys.executable).parent)]), "VIRTUAL_ENV": str(own)}
    before = dict(environ)
    leave_own_environment(environ, workspace, str(own))
    return environ, before


def test_another_project_does_not_get_wrights_python(checkout, tmp_path):
    environ, before = leave(checkout / ".venv", tmp_path / "shop")
    assert "VIRTUAL_ENV" not in environ or environ["VIRTUAL_ENV"] != before["VIRTUAL_ENV"]
    assert environ["PATH"] == before["PATH"].split(os.pathsep, 1)[1]


def test_the_environment_active_before_is_back(checkout, tmp_path):
    shop = environment(tmp_path / "shop/.venv")
    environ, _ = leave(checkout / ".venv", tmp_path / "shop", shop / BIN)
    assert environ["VIRTUAL_ENV"] == str(shop) and environ["PATH"].startswith(str(shop / BIN))


def test_work_on_wright_itself_keeps_it(checkout):
    environ, before = leave(checkout / ".venv", checkout / "src")
    assert environ == before


def test_an_environment_wright_was_installed_into_is_the_users(tmp_path, monkeypatch):
    own = environment(tmp_path / "env")
    monkeypatch.setattr(own_environment, "_PACKAGE", (own / "lib/site-packages/wright").resolve())
    environ, before = leave(own, tmp_path / "shop")
    assert environ == before
