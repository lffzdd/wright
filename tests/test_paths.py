import os
import sys
from pathlib import Path

import pytest

from wright.core.paths import (
    builtin_skills_dir,
    ensure_project_state,
    mcp_config_paths,
    project_id,
    project_mcp_config_path,
    project_skills_dir,
    session_dir,
    skill_directories,
    task_db_path,
    trace_dir,
    user_mcp_config_path,
    user_skills_dir,
    wright_home,
)
from wright.infrastructure.persistence.memory import memory_dir


def test_wright_home_respects_env(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    assert wright_home() == (tmp_path / "home").resolve()


def test_project_state_is_outside_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    workspace = tmp_path / "app"
    workspace.mkdir()
    root = ensure_project_state(workspace)
    assert workspace not in root.parents and root != workspace
    assert session_dir(workspace).is_dir()
    assert trace_dir(workspace).is_dir()
    assert task_db_path(workspace).parent == root
    assert project_id(workspace) in str(root)


def test_same_workspace_reuses_project_id(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    workspace = tmp_path / "app"
    workspace.mkdir()
    assert project_id(workspace) == project_id(workspace / ".")


def test_memory_defaults_under_wright_home(tmp_path, monkeypatch):
    monkeypatch.delenv("WRIGHT_MEMORY_DIR", raising=False)
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    assert memory_dir() == (tmp_path / "home" / "memory").resolve()


def test_skill_directories_prefer_project_over_user(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    workspace = tmp_path / "app"
    workspace.mkdir()
    dirs = skill_directories(workspace)
    assert dirs[0] == project_skills_dir(workspace)
    assert dirs[1:] == [user_skills_dir(), builtin_skills_dir()]
    assert dirs[0] == (workspace / ".wright" / "skills").resolve()


def test_mcp_config_paths_user_then_project(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    workspace = tmp_path / "app"
    workspace.mkdir()
    paths = mcp_config_paths(workspace)
    assert paths[0] == user_mcp_config_path()
    assert paths[1] == project_mcp_config_path(workspace)
    assert paths[0] == (tmp_path / "home" / "mcp.json").resolve()
    assert paths[1] == (workspace / ".wright" / "mcp.json").resolve()


@pytest.mark.skipif(os.name == "nt" and os.getenv("WRIGHT_SANDBOX_INTEGRATION") == "1", reason="uses the installed sandbox")
def test_a_test_that_undoes_its_patches_does_not_reach_the_real_home(monkeypatch):
    monkeypatch.undo()
    assert wright_home() != (Path.home() / ".wright").resolve()


@pytest.mark.skipif(sys.platform == "win32", reason="links need a privilege there")
def test_the_wright_home_is_found_again_when_its_link_changes(tmp_path, monkeypatch):
    from wright.core.paths import wright_home

    base = tmp_path.resolve()
    link = base / "home"
    monkeypatch.setenv("WRIGHT_HOME", str(link))
    assert wright_home() == link  # does not exist yet
    for name in ("one", "two"):
        (base / name).mkdir()
        link.unlink(missing_ok=True)
        link.symlink_to(base / name)
        assert wright_home() == wright_home() == base / name
    (base / "two").rename(base / "three")
    link.unlink()
    link.symlink_to(base / "three")  # the same folder under another name
    assert wright_home() == base / "three"
