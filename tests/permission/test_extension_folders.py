"""An installed skill brings files along: the agent reads and runs them, and changes none."""

import json
import os
from pathlib import Path

import pytest

from tests.permission.test_hardening import dispatcher, setup
from wright.core.paths import user_skills_dir
from wright.core.true_paths import resolved
from wright.domain.model.tool import ToolCall
from wright.domain.policy.permission.scope import AccessScope, PathClass
from wright.infrastructure.tools.file import read_file_tool, write_file_tool


@pytest.fixture
def skill(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    folder = user_skills_dir() / "demo" / "references"
    folder.mkdir(parents=True)
    (folder / "word.md").write_text("walnut")
    (tmp_path / "home" / "agents").mkdir()
    (tmp_path / "home" / "agents" / "a.md").write_text("hidden")
    project = tmp_path / "project"
    project.mkdir()
    return resolved(folder), project


def _call(project, tool, **arguments):
    session, _, service, assembly = setup(project)
    # Nobody has to approve reading; an approval does not make writing possible.
    choice = "deny" if tool is read_file_tool else "allow_once"
    result = dispatcher(session, assembly, tool, choice).execute([ToolCall(tool.name, arguments, "c1")])[0].result
    return result, service.snapshot(session).scope


def test_files_of_a_user_skill_are_read_and_never_written(skill):
    folder, project = skill
    result, scope = _call(project, read_file_tool, file=str(folder / "word.md"))
    assert result.ok and "walnut" in json.dumps(result.data)
    for target in (folder / "word.md", folder / "new.md"):
        assert not _call(project, write_file_tool, file=str(target), content="changed")[0].ok
    assert (folder / "word.md").read_text() == "walnut" and not (folder / "new.md").exists()
    # The rest of Wright's own folder stays closed.
    assert not _call(project, read_file_tool, file=str(folder.parents[2] / "agents" / "a.md"))[0].ok
    assert resolved(user_skills_dir()) in map(Path, scope.roots)
    assert not any(str(path).endswith("skills") for path in scope.blocked)


@pytest.mark.skipif(os.name == "nt", reason="POSIX paths")
def test_a_write_grant_above_does_not_open_a_skill():
    scope = AccessScope("/work", ("/home",), ("/home/w/skills", "/home/w/agents"), writable=("/home",), extensions=("/home/w/skills",))
    assert scope.classify("/home/w/skills/a") == PathClass.IN_GRANTED
    assert scope.classify("/home/w/skills/a", write=True) == PathClass.FORBIDDEN and not scope.can_write("/home/w/skills/a")
    assert scope.classify("/home/w/agents/a") == PathClass.FORBIDDEN and scope.can_write("/home/x")
    # Remembered commands hold when a skill or plugin is installed.
    assert scope.shell_fingerprint("sandbox") == AccessScope(
        "/work", ("/home",), ("/home/w/skills", "/home/w/agents"), writable=("/home",)).shell_fingerprint("sandbox")


@pytest.mark.skipif(os.name == "nt", reason="POSIX paths")
def test_who_opens_the_folder_of_a_skill_works_on_it():
    scope = AccessScope("/home/w/skills/demo", extensions=("/home/w/skills",))
    assert scope.classify("/home/w/skills/demo/SKILL.md", write=True) == PathClass.IN_ORIGIN
    assert scope.can_write("/home/w/skills/demo/SKILL.md")
