from __future__ import annotations

from wright.application.composition.settings import skill_switches
from wright.application.session.dispatch import SLASH_COMMANDS
from wright.application.skills.prompt import catalog_section
from wright.core.paths import project_skills_dir


def test_builtin_skills_load_and_have_free_command_names(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    catalog = skill_switches(tmp_path)
    assert {meta.id for meta in catalog.list_metas()} == {"review", "init"}
    assert catalog.scan_errors() == ()
    assert not {"/review", "/init"} & set(SLASH_COMMANDS)
    assert "/<id>" in catalog_section(catalog.list_metas())


def test_a_project_skill_replaces_the_builtin_one(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    own = project_skills_dir(tmp_path) / "review" / "SKILL.md"
    own.parent.mkdir(parents=True)
    own.write_text("---\nname: review\ndescription: Ours.\n---\n\nOur steps.\n", encoding="utf-8")
    assert skill_switches(tmp_path).get("review").body.strip() == "Our steps."
