"""What an enabled plugin gives a session, and what it cannot do to the person's own files."""

import json
import sys

import pytest

from tests.plugins.conftest import AGENT
from wright.application.agent.subagent import _tools_of
from wright.application.composition.lifecycle_loader import load_lifecycle_manager
from wright.application.execution.roles import CapabilityError
from wright.application.permission.service import PermissionService
from wright.domain.model.session import Session
from wright.domain.policy.permission.scope import PathClass
from wright.infrastructure.config.permission_store import FilePermissionRepository
from wright.infrastructure.storage.agent_definitions import FileAgentDefinitions
from wright.infrastructure.storage.plugins import PluginLibrary, PluginStore
from wright.infrastructure.storage.skill_registry import SkillRegistry
from wright.infrastructure.tools.file import read_file_tool


@pytest.fixture
def installed(home, make):
    def install(name="release", **files):
        root = make(name, **files)
        store = PluginStore()
        return store.install(store.fetch(str(root)))

    return install


def test_skills_and_subagents_beside_the_persons_own(installed, tmp_path):
    own = tmp_path / "skills" / "notes"
    own.mkdir(parents=True)
    (own / "SKILL.md").write_text("---\nname: notes\ndescription: Mine\n---\nb")
    registry = SkillRegistry(tmp_path / "skills", PluginLibrary())
    assert [skill.id for skill in registry.list_metas()] == ["notes"]
    installed(**{"agents/counter.md": AGENT})
    assert sorted(skill.id for skill in registry.list_metas()) == ["notes", "release:notes"]
    assert registry.get("notes").meta.description == "Mine" and registry.get("release:notes").id == "release:notes"
    agents = FileAgentDefinitions([], PluginLibrary())
    assert [entry.name for entry in agents.entries()] == ["release:counter"]

    # web_search is not set up here: the subagent does without it, and gets nothing it did not name.
    definition = agents.get("release:counter")
    glob = type(read_file_tool)(**{**vars(read_file_tool), "name": "glob"})
    assert [tool.name for tool in _tools_of(definition, [read_file_tool, glob])] == ["glob"]
    with pytest.raises(CapabilityError):
        _tools_of(definition, [read_file_tool])

    PluginStore().set_enabled("release", False)
    assert [skill.id for skill in registry.list_metas()] == ["notes"] and agents.entries() == []


def test_hooks_run_with_the_place_of_their_plugin(installed, tmp_path):
    script = "import json,os; print(json.dumps({'decision': 'deny', 'reason': os.environ['CLAUDE_PLUGIN_ROOT']}))"
    plugin = installed(**{"hooks/hooks.json": {"hooks": {"pre_tool_use": [{"command": [sys.executable, "-c", script]}]}}})
    manager = load_lifecycle_manager(tmp_path, "s", trace_dir=tmp_path / "traces", plugins=PluginLibrary())
    assert manager.loaded_hooks == ()  # Settings show the person's own file.
    decision = manager.emit("pre_tool_use", {"tool_name": "shell", "arguments": {}})
    assert decision.decision == "deny" and decision.reason == str(plugin.root)


def test_plugin_folders_are_read_and_never_written(installed, home, tmp_path):
    plugin = installed()
    project = tmp_path / "project"
    project.mkdir()
    scope = PermissionService(FilePermissionRepository(project)).snapshot(Session.create("s", project)).scope
    for path in (plugin.root / "style.md", home / "plugins" / "installed.json"):
        assert scope.classify(str(path)) == PathClass.IN_GRANTED
        assert scope.classify(str(path), write=True) == PathClass.FORBIDDEN and not scope.can_write(str(path))


def test_a_damaged_list_is_not_overwritten(home, make, capsys):
    from wright.interfaces.cli.plugins import run_plugin_command

    path = home / "plugins" / "installed.json"
    path.parent.mkdir(parents=True)
    path.write_text("{")
    assert run_plugin_command(["install", str(make())]) == 1
    assert "damaged" in capsys.readouterr().err and path.read_text() == "{"
    path.write_text(json.dumps({"plugins": {}}))
    assert run_plugin_command(["install", str(make())]) == 0
