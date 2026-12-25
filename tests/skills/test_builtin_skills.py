from __future__ import annotations

import json
import re
from importlib.resources import files

import wright.infrastructure.config as config
from wright.application.composition.settings import skill_switches
from wright.application.session.dispatch import SLASH_COMMANDS
from wright.application.skills.prompt import catalog_section
from wright.core.paths import builtin_skills_dir, project_skills_dir
from wright.domain.policy.permission.settings import shell_rule_matches
from wright.interfaces.i18n import lookup, set_locale
from wright.interfaces.skill_text import localized_skills


def test_builtin_skills_load_and_have_free_command_names(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    catalog = skill_switches(tmp_path)
    assert {meta.id for meta in catalog.list_metas()} == {"commit", "init", "pr", "review"}
    assert catalog.scan_errors() == ()
    assert not {"/commit", "/init", "/pr", "/review"} & set(SLASH_COMMANDS)
    assert "/<id>" in catalog_section(catalog.list_metas())


def test_a_project_skill_replaces_the_builtin_one(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    own = project_skills_dir(tmp_path) / "review" / "SKILL.md"
    own.parent.mkdir(parents=True)
    own.write_text("---\nname: review\ndescription: Ours.\n---\n\nOur steps.\n", encoding="utf-8")
    assert skill_switches(tmp_path).get("review").body.strip() == "Our steps."


def test_the_command_a_skill_shows_is_not_refused():
    body = (builtin_skills_dir() / "commit" / "SKILL.md").read_text(encoding="utf-8")
    (command,) = re.findall(r"```\n(.*?)\n```", body, re.DOTALL)
    # Commit messages quote code.
    command = command.replace("\nEOF", "\nUse `total` instead of $(sum).\nEOF")
    defaults = json.loads((files(config) / "permission_settings.json").read_text(encoding="utf-8"))["permissions"]
    for effect in ("deny", "ask"):
        rules = [rule.removeprefix("shell(").removesuffix(")") for rule in defaults[effect]]
        assert not [rule for rule in rules if shell_rule_matches(rule, command, effect=effect)]


def test_descriptions_are_shown_in_the_interface_language_and_only_for_these_skills(tmp_path, monkeypatch):
    monkeypatch.setenv("WRIGHT_HOME", str(tmp_path / "home"))
    own = [{"id": meta.id, "description": meta.description} for meta in skill_switches(tmp_path).list_metas()]
    # A changed skill file needs its words changed in the catalog too.
    assert own and all(lookup("en", f"skill.{row['id']}") == row["description"] for row in own)
    assert localized_skills(own) == own
    set_locale("zh-CN")
    assert "拉取请求" in {row["id"]: row["description"] for row in localized_skills(own)}["pr"]
    mine = [{"id": "pr", "description": "Our way of opening a pull request"}]
    assert localized_skills(mine) == mine
