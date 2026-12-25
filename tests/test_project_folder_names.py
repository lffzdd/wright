"""A project folder may have any name the file system takes."""

import pytest

from wright.core.paths import project_id, project_state_dir
from wright.domain.model.memory import PROJECT_ID_RE
from wright.domain.model.memory.space import is_space_id, repo_space_id

NAMES = ["我的项目", "проект", "mü", "mu\u0308", "プロジェクト", "a b", "_private_", "².5", "---", "a" * 200, "项" * 85]


@pytest.mark.parametrize("name", NAMES)
def test_every_folder_name_gives_an_id_that_memory_and_the_file_system_take(tmp_path, monkeypatch, name):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    found = project_id(tmp_path / name)
    assert PROJECT_ID_RE.fullmatch(found)
    assert is_space_id(repo_space_id(found))
    project_state_dir(tmp_path / name).mkdir(parents=True)


def test_an_id_that_worked_before_stays_the_same(tmp_path):
    assert project_id(tmp_path / ("a" * 164)).startswith("a" * 164 + "-")
    assert project_id(tmp_path / "我的 项目").startswith("我的-项目-")


@pytest.mark.parametrize("bad", ["", "_a-1", "-a", "../up", "a/b", "a:b", "a b", "a\n", "a" * 182])
def test_anything_that_could_leave_the_folder_is_refused(bad):
    assert PROJECT_ID_RE.fullmatch(bad) is None
    assert not is_space_id(f"repo:{bad}")
