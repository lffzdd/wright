"""skills.disabled: switched-off skills leave the catalog and load_skill refuses them."""

from pathlib import Path

import pytest

from tests.runtime_helpers import tool_runtime_for_session
from wright.application.agent.prompt import AgentPromptManager
from wright.application.composition.settings import (
    disabled_skills,
    skill_of_project,
    write_disabled_skills,
)
from wright.application.skills import EnabledSkills, SkillsOff
from wright.domain.model.session import Session
from wright.domain.model.settings import SettingsError
from wright.domain.model.skills import SkillNotFoundError
from wright.infrastructure.storage.skill_registry import SkillRegistry
from wright.infrastructure.storage.skills import write_skill
from wright.infrastructure.tools.skill_tools import build_skill_tools


def _skills(tmp_path: Path, *ids: str) -> Path:
    directory = tmp_path / "skills"
    for skill_id in ids:
        write_skill(directory, skill_id, name=skill_id, description=f"about {skill_id}", body=f"steps of {skill_id}")
    return directory


def test_disabled_skill_leaves_catalog_and_cannot_be_loaded(tmp_path: Path):
    off: list[str] = ["beta"]
    catalog = EnabledSkills(SkillRegistry(_skills(tmp_path, "alpha", "beta")), lambda: SkillsOff(tuple(off)))
    session = Session.create("goal", tmp_path)
    tools = build_skill_tools(catalog)
    manager = AgentPromptManager(session, skills=catalog, schema_tools=tools)

    text = manager.skill_catalog_section()
    assert "- alpha:" in text and "beta" not in text
    runtime = tool_runtime_for_session(session, workspace_dir=tmp_path)
    refused = tools[0].call({"skill_id": "beta"}, runtime)
    assert not refused.ok and "turned off" in refused.err
    assert [meta.id for meta in catalog.all_metas()] == ["alpha", "beta"]

    # Turning a skill off mid-session leaves the prompt and tool list as they
    # were, so the cache holds; loading it is refused from then on.
    off.append("alpha")
    assert [tool.name for tool in manager.visible_schema_tools()] == ["load_skill"]
    assert manager.skill_catalog_section() == text
    refused = tools[0].call({"skill_id": "alpha"}, runtime)
    assert not refused.ok and "turned off" in refused.err
    # A new session starts without it.
    assert AgentPromptManager(session, skills=catalog, schema_tools=tools).skill_catalog_section() == ""


def _project_catalog(project: Path, directory: Path) -> EnabledSkills:
    return EnabledSkills(SkillRegistry(directory), disabled_skills(project), write_disabled_skills(project),
                         of_project=skill_of_project(project))


def test_a_switch_counts_in_every_project_unless_told_otherwise(tmp_path: Path):
    shared = _skills(tmp_path, "alpha", "beta")
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    here, there = _project_catalog(one, shared), _project_catalog(two, shared)

    here.set_enabled("alpha", False)
    here.set_enabled("beta", False, here=True)
    assert here.disabled() == {"alpha", "beta"} and there.disabled() == {"alpha"}
    # The other project has beta still, which its row has to say.
    assert here.off_here() == {"beta"}
    assert {row["id"]: (row["enabled"], row["off_here"]) for row in here.rows()} == {"alpha": (False, False), "beta": (False, True)}

    # On is on, whichever list had it.
    here.set_enabled("alpha", True)
    here.set_enabled("beta", True)
    assert here.disabled() == there.disabled() == frozenset()


def test_a_skill_of_the_project_is_switched_there_and_leaves_the_user_file_alone(tmp_path: Path):
    project = tmp_path / "project"
    project.mkdir()
    own = _project_catalog(project, _skills(project, "deploy"))
    own.set_enabled("deploy", False)
    assert '"deploy"' in (project / ".wright" / "settings.json").read_text(encoding="utf-8")
    assert disabled_skills(None)().ids() == frozenset()
    # No other project has it, so there is nothing to tell apart.
    assert own.off_here() == frozenset()


def test_switch_writes_project_settings_and_applies_on_next_read(tmp_path: Path):
    project = tmp_path / "project"
    project.mkdir()
    catalog = EnabledSkills(
        SkillRegistry(_skills(tmp_path, "alpha", "beta")),
        disabled_skills(project),
        write_disabled_skills(project),
    )

    catalog.set_enabled("beta", False, here=True)
    assert catalog.disabled() == {"beta"}
    assert '"beta"' in (project / ".wright" / "settings.json").read_text(encoding="utf-8")
    assert [meta.id for meta in catalog.list_metas()] == ["alpha"]

    catalog.set_enabled("beta", True)
    assert catalog.disabled() == frozenset()
    assert [meta.id for meta in catalog.list_metas()] == ["alpha", "beta"]


def test_switch_refuses_unknown_skill_and_env_override(tmp_path: Path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    catalog = EnabledSkills(SkillRegistry(_skills(tmp_path, "alpha")), disabled_skills(project), write_disabled_skills(project))
    with pytest.raises(SkillNotFoundError, match="Unknown skill"):
        catalog.set_enabled("nope", False)

    monkeypatch.setenv("WRIGHT_DISABLED_SKILLS", "alpha")
    with pytest.raises(SettingsError, match="WRIGHT_DISABLED_SKILLS"):
        catalog.set_enabled("alpha", True)
    assert catalog.disabled() == {"alpha"}
