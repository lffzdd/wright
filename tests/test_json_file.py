"""Files with the user's choices keep the rest when one choice changes, whatever happens meanwhile."""

import errno
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from wright.application.workspace.catalog import WorkspaceCatalog
from wright.core.json_file import replace_text
from wright.core.preferences import load_preferences, save_preference
from wright.infrastructure.config.project_answers import ProjectAnswers


def _answers(path, name):
    ProjectAnswers(path, path.parent).decide(name, "1", True)


def _projects(path, name):
    (path.parent / name).mkdir(exist_ok=True)
    WorkspaceCatalog(path).register(path.parent / name)


CHANGES = pytest.mark.parametrize("change", [_answers, _projects, lambda path, name: save_preference(name, 1, path)],
                                  ids=["answers", "projects", "preferences"])


@CHANGES
def test_a_choice_does_not_replace_others_that_could_not_be_read(tmp_path, monkeypatch, change):
    target = tmp_path / "choices.json"
    change(target, "first")
    before, read = target.read_text(), Path.read_text

    def fails(self, *args, **kwargs):
        if self == target:
            raise OSError(errno.EMFILE, "Too many open files")
        return read(self, *args, **kwargs)

    with monkeypatch.context() as broken:
        broken.setattr(Path, "read_text", fails)
        with pytest.raises(OSError, match="Too many"):
            change(target, "second")
    assert target.read_text() == before
    change(target, "second")
    assert "first" in target.read_text() and "second" in target.read_text()


@CHANGES
@pytest.mark.parametrize("damaged", ['{"projects": [{"x": ', "[1]"])
def test_a_damaged_file_is_kept_beside_the_new_one(tmp_path, change, damaged):
    target = tmp_path / "choices.json"
    target.write_text(damaged)
    change(target, "first")
    assert "first" in target.read_text()
    assert (tmp_path / "choices.json.unreadable").read_text() == damaged


def test_an_answer_that_cannot_be_read_approves_nothing(tmp_path):
    target = tmp_path / "answers.json"
    answers = ProjectAnswers(target, tmp_path)
    answers.decide("name", "1", True)
    assert answers.answer("name", "1") is True
    target.write_text("{")
    assert answers.answer("name", "1") is None


def test_two_processes_that_add_projects_lose_none(tmp_path):
    target = tmp_path / "workspaces.json"
    script = """import sys
from pathlib import Path
from wright.application.workspace.catalog import WorkspaceCatalog
target, mine = Path(sys.argv[1]), sys.argv[2]
for number in range(15):
    root = target.parent / f"{mine}{number}"
    root.mkdir()
    WorkspaceCatalog(target).register(root)
"""
    running = [subprocess.Popen([sys.executable, "-c", script, str(target), name]) for name in ("a", "b", "c")]
    assert [process.wait(30) for process in running] == [0, 0, 0]
    assert len(json.loads(target.read_text())["projects"]) == 45


def test_preferences_that_cannot_be_read_are_empty(tmp_path):
    (tmp_path / "preferences.json").write_text("[")
    assert load_preferences(tmp_path / "preferences.json") == {}


def test_a_file_somebody_reads_is_replaced_a_moment_later(tmp_path, monkeypatch):
    """Windows refuses to replace a file that is open; the reader is done at once."""
    target = tmp_path / "status.json"
    target.write_text("old", encoding="utf-8")
    real, refused = os.replace, []

    def replace(source, destination):
        if len(refused) < 2:
            error = PermissionError(13, "Access is denied")
            error.winerror = 5
            refused.append(destination)
            raise error
        real(source, destination)

    monkeypatch.setattr(os, "replace", replace)
    replace_text(target, "new", mode=0o600)

    assert target.read_text(encoding="utf-8") == "new" and len(refused) == 2
